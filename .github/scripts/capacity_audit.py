"""Read-only size audit and exact partition rehearsal for remaining growing datasets."""
import sys,json,hashlib,gzip,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"collector"))
from kv import KV
import cube_storage as cs

LIMIT=25*1024*1024
WARN=20*1024*1024
def partition(value):
    # ID-based partition is stable across changes to listing status or date.
    # Preserve the original order as well as every top-level and listing field.
    ads=value["ads"];groups={}
    for aid,record in ads.items():
        bucket=hashlib.sha256(aid.encode()).hexdigest()[0]
        groups.setdefault(bucket,{})[aid]=record
    extras={k:v for k,v in value.items() if k!="ads"}
    pieces={k:cs.encode({"ads":v}) for k,v in groups.items()}
    manifest={"extras":extras,"order":list(ads),"parts":{k:{"bytes":len(v),"sha256":cs.digest(v)} for k,v in pieces.items()}}
    rebuilt={}
    for k,data in pieces.items():
        assert cs.digest(data)==manifest["parts"][k]["sha256"]
        for aid,r in cs.decode(data)["ads"].items():
            assert aid not in rebuilt
            rebuilt[aid]=r
    result={**extras,"ads":{aid:rebuilt[aid] for aid in manifest["order"]}}
    assert result==value and list(result["ads"])==list(ads)
    return {"records":len(ads),"parts":len(pieces),"largest_part_bytes":max(map(len,pieces.values()),default=0),
            "total_part_bytes":sum(map(len,pieces.values())),"manifest_bytes":len(cs.encode(manifest)),"exact":True}

def main():
    kv=KV()
    for attempt in range(12):
        before=kv._get_bytes("status")
        manifest=cs.manifest(kv)
        raw={n:kv._get_bytes(n) for n in ("state","catalog","fast","cube")}
        if not all(raw.values()):raise RuntimeError("Missing source dataset")
        status=cs.decode(before)
        state=cs.decode(raw["state"]);cat=cs.decode(raw["catalog"]);fast=cs.decode(raw["fast"])
        if cs.primary(manifest) and status.get("quality")!="error" and status.get("last_run")==state.get("last_run")==cat.get("generated")==manifest.get("generated") and before==kv._get_bytes("status") and manifest==cs.manifest(kv):
            break
        time.sleep(10)
    else:raise RuntimeError("No matching committed source generation")
    reports={}
    for name,value in (("state",state),("catalog",cat),("fast",fast)):
        reports[name]={"current_bytes":len(raw[name]),"limit_bytes":LIMIT,"warning":len(raw[name])>=WARN,**partition(value)}
    reports["frozen_cube"]={"current_bytes":len(raw["cube"]),"warning":len(raw["cube"])>=WARN}
    reports["monthly_cube"]={"months":len(manifest["months"]),"largest_part_bytes":max(m["bytes"] for m in manifest["months"].values()),"total_bytes":sum(m["bytes"] for m in manifest["months"].values())}
    print(json.dumps({"verified":True,"generation":manifest["generated"],"fast_generation":fast.get("updated"),"datasets":reports,"source_writes":0,"deleted_keys":0}))
if __name__=="__main__":main()
