"""Verified monthly derivative of the complete operational cube; never prunes source."""
import gzip, hashlib, json, os, re, sys, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"collector"))
from kv import KV
import cube_storage as cs

def encode(obj):
    return gzip.compress(json.dumps(obj,ensure_ascii=False,separators=(",",":"),sort_keys=False).encode(),compresslevel=6,mtime=0)

def decode(data):
    if data is None:raise RuntimeError("Missing source dataset")
    return json.loads(gzip.decompress(data) if data[:2]==b"\x1f\x8b" else data)

def digest(data):return hashlib.sha256(data).hexdigest()

def split(cube):
    assert isinstance(cube,dict) and isinstance(cube["days"],dict)
    groups={}
    for day,value in cube["days"].items():
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}",day)
        groups.setdefault(day[:7],{})[day]=value
    extra={k:v for k,v in cube.items() if k!="days"}
    return extra,{month:encode({"days":days}) for month,days in sorted(groups.items())}

def assemble(extra,parts):
    days={}
    for month,data in parts.items():
        p=decode(data)["days"]
        assert all(day.startswith(month+"-") for day in p)
        assert not set(days).intersection(p)
        days.update(p)
    return {**extra,"days":days}

def publish(kv):
    primary=cs.manifest(kv)
    if cs.primary(primary):
        cube=cs.read(kv,primary)
        print(json.dumps({"verified":True,"primary":True,"days":len(cube["days"]),"months":len(primary["months"]),"source_writes":0,"deleted_keys":0}))
        return
    for attempt in range(3):
        before=kv.get_bytes("status")
        source=kv.get_bytes("cube")
        cat=kv.get_json("catalog")
        after=kv.get_bytes("status")
        status=decode(before)
        if before==after and status.get("quality")!="error" and cat.get("generated")==status.get("last_run"):
            break
        time.sleep(3)
    else:raise RuntimeError("No consistent complete source")
    cube=decode(source)
    extra,parts=split(cube)
    assert assemble(extra,parts)==cube
    prior=kv.get_json("cube_month_manifest",default={}) or {}
    prior_months=prior.get("months",{})
    old_days=set(prior.get("dates",[]))
    if not old_days.issubset(cube["days"]):
        raise RuntimeError("Source lost previously published historical days; refusing to replace index")
    meta={};verified={};written=0
    for month,data in parts.items():
        sha=digest(data);name="cube-month:"+month
        old=prior_months.get(month,{})
        current=kv.get_bytes(name)
        if current is None or digest(current)!=sha:
            kv.put_bytes(name,data)
            written+=1
            for delay in (1,2,4,8,15,30,30):
                current=kv.get_bytes(name)
                if current is not None and digest(current)==sha:break
                time.sleep(delay)
        if current is None or digest(current)!=sha:raise RuntimeError("KV readback not yet consistent for "+month)
        verified[month]=current
        keys=sorted(decode(current)["days"])
        meta[month]={"key":name,"sha256":sha,"bytes":len(data),"days":len(keys),"first":keys[0],"last":keys[-1]}
    assert assemble(extra,verified)==cube
    dates=sorted(cube["days"])
    first_full=next((d for d in dates if len(cube["days"][d].get("runs",[]))>=10),None)
    manifest={"v":1,"generated":status["last_run"],"source_sha256":digest(source),"dates":dates,"first_full":first_full,"extra":extra,"months":meta}
    if kv.get_bytes("status")!=before or digest(kv.get_bytes("cube"))!=digest(source):
        raise RuntimeError("Collector advanced; old manifest kept and client must fall back")
    if cs.primary(cs.manifest(kv)):
        raise RuntimeError("Primary storage activated; derivative must not overwrite it")
    if manifest!=prior:
        kv.put_bytes("cube_month_manifest",encode(manifest))
    for delay in (1,2,4,8,15,30,30):
        if kv.get_json("cube_month_manifest")==manifest:break
        time.sleep(delay)
    else:raise RuntimeError("Manifest readback not yet consistent")
    print(json.dumps({"verified":True,"days":len(dates),"first":dates[0],"last":dates[-1],"months":{k:{"days":v["days"],"bytes":v["bytes"]} for k,v in meta.items()},"original_bytes":len(source),"monthly_bytes":sum(v["bytes"] for v in meta.values()),"months_written":written,"generated":status["last_run"],"source_writes":0,"deleted_keys":0}))

if __name__=="__main__":
    publish(KV())
