"""Single guarded activation, under the same concurrency lock as collector.
Never delete original keys. Back up exact generation, independently download and
decrypt it, stage parts, verify live authenticated preview, then switch.
"""
import base64
import datetime as dt
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"collector"))
from kv import KV
import cube_storage as cs
import packed_storage as ps

CORE=("state","catalog","fast","cube","status")
AAD=b"kufar-packed-activation-v1"
def digest(b):return hashlib.sha256(b).hexdigest()
def derive(salt):
    key=os.environ["RADAR_KEY"].strip()
    if len(key)<24:raise RuntimeError("Backup key too short")
    return Scrypt(salt=salt,length=32,n=2**17,r=8,p=1).derive(key.encode())
def quota(kv):
    today=dt.datetime.now(dt.timezone.utc).date()
    q="""query KvOperations($accountTag:string!,$start:Date,$end:Date){
      viewer { accounts(filter:{accountTag:$accountTag}){
       kvOperationsAdaptiveGroups(filter:{date_geq:$start,date_leq:$end},limit:10000){
        sum{requests} dimensions{date actionType}
       }
      }}
    }"""
    try:
        r=kv.s.post("https://api.cloudflare.com/client/v4/graphql",json={"query":q,"variables":{"accountTag":kv.account,"start":str(today-dt.timedelta(days=3)),"end":str(today)}},timeout=30)
        j=r.json()
        if r.status_code!=200 or j.get("errors"):
            print(json.dumps({"quota_readable":False,"http_status":r.status_code}))
            return False
        groups=j["data"]["viewer"]["accounts"][0]["kvOperationsAdaptiveGroups"]
        totals={}
        for g in groups:
            if g["dimensions"]["actionType"]=="write":
                day=g["dimensions"]["date"]
                totals[day]=totals.get(day,0)+g["sum"]["requests"]
        if not totals:
            print(json.dumps({"quota_readable":False,"reason":"no write metrics"}))
            return False
        # Max 48 slots per day, although overnight collection is paused.
        # Allow 3 extra writes per slot for the current one-pack datasets.
        predicted=max(totals.values())+48*3+12
        print(json.dumps({"quota_readable":True,"daily_writes":totals,"projected_max":predicted,"safe":predicted<=850}))
        return predicted<=850
    except Exception as e:
        print(json.dumps({"quota_readable":False,"error_type":type(e).__name__}))
        return False

def host(kv):
    # Reuse the existing worker identity and secret; never print authenticated URLs.
    r=kv.s.get(f"https://api.cloudflare.com/client/v4/accounts/{kv.account}/workers/subdomain",timeout=30)
    r.raise_for_status()
    sub=r.json()["result"]["subdomain"]
    if not sub or not all(c.isalnum() or c=="-" for c in sub):raise RuntimeError("Invalid worker hostname")
    return "https://radar."+sub+".workers.dev"

def worker_request(kv,path,preview=False):
    params={"k":os.environ["RADAR_KEY"].strip()}
    if preview:params["partition_preview"]="1"
    try:
        # requests handles gzip (including all concatenated members).
        r=requests.get(host(kv)+path,params=params,timeout=60,headers={"Cache-Control":"no-cache"})
        if r.status_code!=200:raise RuntimeError("Worker HTTP "+str(r.status_code))
        return r
    except requests.RequestException:
        raise RuntimeError("Authenticated worker request failed") from None

def current(kv):
    status=kv.get_json("status")
    if status.get("quality")=="error" or not status.get("last_run"):raise RuntimeError("Source collection not ready")
    gen=status["last_run"]
    values={n:kv.get_bytes(n) for n in CORE}
    if not all(values.values()):raise RuntimeError("Incomplete source")
    for n in ps.NAMES:
        if cs.decode(values[n]).get(ps.GEN[n])!=gen:raise RuntimeError("Source generation mismatch: "+n)
    if cs.decode(values["status"])!=status or kv.get_json("status")!=status:
        raise RuntimeError("Source changed during backup")
    if cs.primary(cs.manifest(kv)) and cs.manifest(kv)["generated"]!=gen:raise RuntimeError("Cube generation mismatch")
    return gen,values

def prepare(kv):
    if ps.enabled(kv):raise RuntimeError("Already active; use audit")
    response=worker_request(kv,"/")
    if response.headers.get("X-Radar-Partition-Protocol")!=ps.FORMAT:
        raise RuntimeError("Packed dashboard deployment not confirmed")
    gen,values=current(kv)
    obj={"generation":gen,"values":{n:base64.b64encode(b).decode() for n,b in values.items()},
         "sha256":{n:digest(b) for n,b in values.items()},"quota_ok":quota(kv)}
    salt,nonce=os.urandom(16),os.urandom(12)
    blob=b"KPACK1"+salt+nonce+AESGCM(derive(salt)).encrypt(nonce,gzip.compress(json.dumps(obj,separators=(",",":")).encode()),AAD)
    Path("partition-backup").mkdir(exist_ok=True)
    Path("partition-backup/activation.enc").write_bytes(blob)
    print(json.dumps({"backup_generation":gen,"encrypted_bytes":len(blob),"sha256":digest(blob),"production_writes":0}))

def restore(path):
    blob=Path(path).read_bytes()
    if blob[:6]!=b"KPACK1":raise RuntimeError("Invalid backup format")
    obj=json.loads(gzip.decompress(AESGCM(derive(blob[6:22])).decrypt(blob[22:34],blob[34:],AAD)))
    values={n:base64.b64decode(b,validate=True) for n,b in obj["values"].items()}
    assert set(values)==set(CORE)
    for n,b in values.items():assert digest(b)==obj["sha256"][n]
    return obj,values

def verify_worker(kv,expected,preview=False):
    result={}
    for n in ("catalog","fast"):
        r=worker_request(kv,"/d/"+n,preview)
        if r.headers.get("X-Radar-Storage")!=ps.FORMAT:raise RuntimeError("Worker did not serve packed data")
        if r.json()!=expected[n] or list(r.json()["ads"])!=list(expected[n]["ads"]):
            raise RuntimeError("Worker reconstruction differs: "+n)
        result[n]={"records":len(expected[n]["ads"]),"exact":True,"status":r.status_code}
    return result

def verify_worker_retry(kv,expected,preview=False):
    for delay in (1,2,4,8,15,30,30):
        try:return verify_worker(kv,expected,preview)
        except RuntimeError:time.sleep(delay)
    return verify_worker(kv,expected,preview)

def activate(kv):
    if ps.enabled(kv):raise RuntimeError("Already active; use audit")
    obj,backup=restore("readback/activation.enc")
    gen,values=current(kv)
    if gen!=obj["generation"] or any(cs.decode(values[n])!=cs.decode(backup[n]) for n in CORE):
        raise RuntimeError("Source changed after backup")
    expected={n:cs.decode(values[n]) for n in ps.NAMES}
    reports={}
    for n in ps.NAMES:
        prior=ps.manifest(kv,n)
        m=ps.stage(kv,n,expected[n],prior)
        ps.publish(kv,n,m,prior)
        assert cs.decode(ps.read_bytes(kv,n))==expected[n]
        reports[n]={"records":m["records"],"parts":sum(len(p["parts"]) for p in m["packs"]),"packs":len(m["packs"]),"bytes":sum(p["bytes"] for p in m["packs"])}
    print(json.dumps({"real_packs_staged":True,"backup_restored":True,"generation":gen,"datasets":reports,"deleted_keys":0}))
    print(json.dumps({"preview_verified":verify_worker_retry(kv,expected,True)}))
    # Do not activate if account-wide free write budget is unknown or inadequate.
    if not obj["quota_ok"] or any(r["packs"]!=1 for r in reports.values()):
        raise RuntimeError("Activation blocked by free-tier quota gate; verified shadow packs retained")
    if kv.get_json("status")!=cs.decode(values["status"]):raise RuntimeError("Status changed")
    for n in ps.NAMES:
        assert kv._raw_get_bytes(n)==values[n]
    # All original datasets and raw history remain intact. Only marker + status change.
    try:
        mode=cs.encode({"primary":True,"format":ps.FORMAT})
        # The Worker and Python readers accept gzip-compressed marker.
        kv.put_bytes(ps.MODE,mode);cs.verify(kv,ps.MODE,mode)
        kv.put_json("status",cs.decode(values["status"]))
        assert kv.get_json("status")["partition_storage"]==ps.FORMAT
        for n in ps.NAMES:assert kv.get_json(n)==expected[n]
        api=verify_worker_retry(kv,expected)
        assert all(kv._raw_get_bytes(n)==values[n] for n in ps.NAMES)
    except Exception:
        # Rollback is safe only while this workflow holds the collector lock.
        kv.put_bytes("status",values["status"]);cs.verify(kv,"status",values["status"])
        mode=cs.encode({"primary":False,"format":ps.FORMAT})
        kv.put_bytes(ps.MODE,mode);cs.verify(kv,ps.MODE,mode)
        print("Activation rolled back; original datasets preserved")
        raise
    print(json.dumps({"activated":True,"generation":gen,"datasets":reports,"worker_verified":api,"backup_restored":True,"legacy_preserved":True,"deleted_keys":0}))

if __name__=="__main__":
    kv=KV()
    if sys.argv[1]=="prepare":prepare(kv)
    elif sys.argv[1]=="activate":activate(kv)
    else:raise SystemExit("Unknown phase")
