"""Prepare and activate primary monthly cube with verified permanent checkpoint.
Run only within collector concurrency lock and after deployed API protocol check.
"""
import base64,gzip,hashlib,json,os,re,subprocess,sys,tempfile,time
from datetime import datetime,timezone
from pathlib import Path
import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"collector"))
from kv import KV
import cube_storage as cs

HOST="https://radar.katlinskaya-antonina.workers.dev"
REPO="katlinskayaantonina-jpg/kufar-novostroyki-radar"
def gh(*args):return subprocess.check_output(["gh",*args],text=True).strip()
def request(path,**params):
    try:
        r=requests.get(HOST+path,params={"k":os.environ["RADAR_KEY"],**params},timeout=90)
    except requests.RequestException:
        raise RuntimeError("Protected API unavailable") from None
    if r.status_code!=200:raise RuntimeError("Protected API HTTP "+str(r.status_code))
    return r
def protocol_ready():
    for _ in range(12):
        try:
            if request("/").headers.get("X-Radar-Storage-Protocol")=="monthly-primary-v2":return
        except RuntimeError:pass
        time.sleep(10)
    raise RuntimeError("New Worker protocol is not deployed; no primary writes")
def checkpoint(data,generated):
    secret=os.environ["RADAR_KEY"].strip()
    if len(secret)<24:raise RuntimeError("Strong archive secret required")
    def derive(salt):return Scrypt(salt=salt,length=32,n=2**17,r=8,p=1).derive(secret.encode())
    package={"v":1,"generated":generated,"files":{k:{"sha256":cs.digest(v),"bytes":len(v),"data":base64.b64encode(v).decode()} for k,v in data.items()}}
    payload=gzip.compress(json.dumps(package,separators=(",",":")).encode())
    salt,nonce=os.urandom(16),os.urandom(12)
    magic=b"RCP1";aad=b"radar-cube-primary-cutover-v1"
    enc=magic+salt+nonce+AESGCM(derive(salt)).encrypt(nonce,payload,aad)
    def verify(blob):
        assert blob[:4]==magic
        result=json.loads(gzip.decompress(AESGCM(derive(blob[4:20])).decrypt(blob[20:32],blob[32:],aad)))
        assert result==package
        for name,value in result["files"].items():
            raw=base64.b64decode(value["data"],validate=True)
            assert raw==data[name] and cs.digest(raw)==value["sha256"]
    verify(enc);sha=cs.digest(enc);now=datetime.now(timezone.utc)
    tag="radar-history-"+now.strftime("%Y-%m")
    name="cube-cutover-"+now.strftime("%Y%m%dT%H%M%SZ")+"-"+sha[:16]+".enc"
    if subprocess.run(["gh","release","view",tag,"-R",REPO],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode!=0:
        gh("release","create",tag,"-R",REPO,"--target",os.environ["GITHUB_SHA"],"--title","Encrypted radar history "+now.strftime("%Y-%m"),"--notes","Verified encrypted history. No automatic expiration.","--latest=false")
    with tempfile.TemporaryDirectory() as d,tempfile.TemporaryDirectory() as rd:
        file=Path(d,name);file.write_bytes(enc)
        gh("release","upload",tag,str(file),"-R",REPO)
        gh("release","download",tag,"-R",REPO,"-p",name,"-D",rd)
        downloaded=Path(rd,name).read_bytes()
        assert cs.digest(downloaded)==sha
        verify(downloaded)
    return {"release":tag,"asset":name,"sha256":sha,"bytes":len(enc)}
def check_api(m,cube):
    for month,meta in m["months"].items():
        slot=meta["key"].split(":")[-1]
        r=request("/d/month/"+month,sha=meta["sha256"],slot=slot)
        assert r.headers.get("ETag")=='"'+meta["sha256"]+'"'
        assert r.json()=={"days":{d:v for d,v in cube["days"].items() if d.startswith(month+"-")}}
def main():
    assert os.environ["GITHUB_REPOSITORY"]==REPO
    protocol_ready();kv=KV();prior=cs.manifest(kv)
    if cs.primary(prior):
        cube=cs.read(kv,prior);check_api(prior,cube)
        print(json.dumps({"verified":True,"already_primary":True,"days":len(cube["days"])}));return
    status=kv._get_bytes("status");state=kv._get_bytes("state");catalog=kv._get_bytes("catalog");legacy=kv._get_bytes("cube")
    assert all((status,state,catalog,legacy))
    current=cs.decode(status);generated=current["last_run"]
    assert current["quality"]!="error" and cs.decode(state)["last_run"]==generated==cs.decode(catalog)["generated"]
    cube=cs.decode(legacy)
    assert len(cube["days"])>=80
    assert prior and not cs.primary(prior)
    # Durable encrypted cutover checkpoint includes all operational core data.
    fast=kv._get_bytes("fast");assert fast
    saved=checkpoint({"state":state,"catalog":catalog,"cube":legacy,"status":status,"fast":fast,"cube_month_manifest":cs.encode(prior)},generated)
    staged=cs.stage(kv,cube,generated,prior)
    assert cs.read(kv,staged,False)==cube
    for _ in range(7):
        try:check_api(staged,cube);break
        except (RuntimeError,AssertionError):time.sleep(10)
    else:raise RuntimeError("Staged private month API not verified")
    assert kv._get_bytes("status")==status and kv._get_bytes("cube")==legacy and kv._get_bytes("state")==state and kv._get_bytes("catalog")==catalog
    try:
        cs.commit(kv,staged,prior)
        for _ in range(7):
            try:
                assert request("/d/months").json()==staged
                full=request("/d/cube")
                assert full.headers.get("X-Radar-Storage")=="monthly-primary-v1"
                assert full.json()==cube
                assert kv.get_json("cube")==cube
                assert cs.decode(kv.get_bytes("cube"))==cube
                break
            except (RuntimeError,AssertionError,ValueError):time.sleep(10)
        else:raise RuntimeError("Published primary API did not match checkpoint")
    except Exception:
        # Only the manifest is rolled back; original cube and all new copies remain.
        assert kv._get_bytes("status")==status and kv._get_bytes("cube")==legacy
        raw=cs.encode({"v":1,"primary":False,"rollback_generation":generated});kv.put_bytes(cs.MANIFEST,raw);cs.verify(kv,cs.MANIFEST,raw)
        raise
    print(json.dumps({"verified":True,"primary":True,"generated":generated,"days":len(cube["days"]),"months":len(staged["months"]),"monthly_bytes":sum(x["bytes"] for x in staged["months"].values()),"legacy_unchanged":kv._get_bytes("cube")==legacy,"checkpoint":saved,"deleted_keys":0}))
if __name__=="__main__":main()
