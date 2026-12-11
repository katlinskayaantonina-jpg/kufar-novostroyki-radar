"""Read-only acceptance after the first real collection using packed storage."""
import base64,gzip,json,os
from pathlib import Path
from activate_packed_storage import KV,cs,ps,current,verify_worker_retry,digest,derive,AESGCM,AAD,restore

def output(name,value):
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write(f"{name}={value}\n")

def main():
    kv=KV()
    if not ps.enabled(kv):
        output("ready","false");print("Primary storage not active; no acceptance claimed");return
    gen,values=current(kv)
    frozen=cs.decode(kv._raw_get_bytes("state"))["last_run"]
    if gen<=frozen:
        output("ready","false");print("No new committed collection after activation");return
    expected={n:cs.decode(values[n]) for n in ps.NAMES}
    report={"generation":gen,"frozen_generation":frozen,"datasets":{}}
    for n in ps.NAMES:
        m=ps.manifest(kv,n)
        old=cs.decode(kv._raw_get_bytes(n))
        assert set(old["ads"]).issubset(expected[n]["ads"])
        assert m["generated"]==gen
        assert gzip.decompress(ps.read_bytes(kv,n))==gzip.decompress(values[n])
        report["datasets"][n]={"records":m["records"],"raw_sha256":m["raw_sha256"],"packs":len(m["packs"]),"parts":sum(len(p["parts"]) for p in m["packs"]),"all_legacy_ids_preserved":True}
    report["api"]=verify_worker_retry(kv,expected)
    assert kv.get_json("status")["last_run"]==gen
    obj={"generation":gen,"values":{n:base64.b64encode(b).decode() for n,b in values.items()},"sha256":{n:digest(b) for n,b in values.items()}}
    salt,nonce=os.urandom(16),os.urandom(12)
    blob=b"KPACK1"+salt+nonce+AESGCM(derive(salt)).encrypt(nonce,gzip.compress(json.dumps(obj,separators=(",",":")).encode()),AAD)
    Path("packed-acceptance").mkdir(exist_ok=True)
    Path("packed-acceptance/acceptance.enc").write_bytes(blob)
    Path("packed-report.json").write_text(json.dumps(report),encoding="utf-8")
    print(json.dumps({**report,"verified_real_collection":True,"production_writes":0,"deleted_keys":0}))
    output("ready","true")

def readback():
    obj,values=restore("readback/acceptance.enc")
    report=json.loads(Path("packed-report.json").read_text())
    assert obj["generation"]==report["generation"]
    for n in ps.NAMES:
        data=cs.decode(values[n])
        assert len(data["ads"])==report["datasets"][n]["records"]
        assert digest(gzip.decompress(values[n]))==report["datasets"][n]["raw_sha256"]
    assert cs.decode(values["status"])["last_run"]==obj["generation"]
    print(json.dumps({"backup_restored":True,"generation":obj["generation"],"datasets":len(values),"production_writes":0}))

if __name__=="__main__":
    import sys
    if len(sys.argv)>1 and sys.argv[1]=="readback":readback()
    else:main()
