"""Read-only size audit and exact partition rehearsal for remaining growing datasets."""
import sys,json,hashlib,gzip,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"collector"))
from kv import KV
import cube_storage as cs
import packed_storage as ps
import datetime as dt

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
    active=ps.enabled(kv)
    if active:
        for name in ps.NAMES:
            m=ps.manifest(kv,name)
            assert ps.read_bytes(kv,name)==raw[name]
            physical=[x["bytes"] for x in m["packs"]]
            reports[name].update({"packed_primary":True,"physical_packs":len(physical),
                "largest_physical_bytes":max(physical),"logical_parts":sum(len(x["parts"]) for x in m["packs"]),
                "max_physical_packs":ps.MAX_PACKS,"warning":len(physical)>=3})
    # Account-wide metrics, not only the radar namespace. Never log credentials.
    today=dt.datetime.now(dt.timezone.utc).date()
    q="query($accountTag:string!,$start:Date,$end:Date){viewer{accounts(filter:{accountTag:$accountTag}){kvOperationsAdaptiveGroups(filter:{date_geq:$start,date_leq:$end},limit:10000){sum{requests} dimensions{date actionType}}}}}"
    usage={"available":False}
    try:
        response=kv.s.post("https://api.cloudflare.com/client/v4/graphql",json={"query":q,"variables":{"accountTag":kv.account,"start":str(today-dt.timedelta(days=3)),"end":str(today)}},timeout=30)
        data=response.json()
        if response.ok and not data.get("errors"):
            totals={}
            for g in data["data"]["viewer"]["accounts"][0]["kvOperationsAdaptiveGroups"]:
                if g["dimensions"]["actionType"]=="write":
                    day=g["dimensions"]["date"]
                    totals[day]=totals.get(day,0)+g["sum"]["requests"]
            if totals:
                peak=max(totals.values())
                usage={"available":True,"daily_writes":totals,"peak":peak,"warning":peak>=800,"limit":1000}
        else:usage["http_status"]=response.status_code
    except Exception as e:usage["error_type"]=type(e).__name__
    reports["kv_account_writes"]=usage
    reports["frozen_cube"]={"current_bytes":len(raw["cube"]),"warning":len(raw["cube"])>=WARN}
    reports["monthly_cube"]={"months":len(manifest["months"]),"largest_part_bytes":max(m["bytes"] for m in manifest["months"].values()),"total_bytes":sum(m["bytes"] for m in manifest["months"].values())}
    print(json.dumps({"verified":True,"generation":manifest["generated"],"fast_generation":fast.get("updated"),"packed_primary":active,"datasets":reports,"source_writes":0,"deleted_keys":0}))
    if active and (any(reports[n]["warning"] for n in ps.NAMES) or usage.get("warning")):
        raise RuntimeError("Packed storage or account write quota approaching safety limit")
if __name__=="__main__":main()
