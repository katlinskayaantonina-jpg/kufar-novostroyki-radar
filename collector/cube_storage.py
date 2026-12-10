"""Authoritative monthly analytics storage. Keep old revision until verified publication.

No age-based retention, deletion or automatic downgrade to stale legacy data.
Each month alternates between two slots, so a failed staging write cannot
overwrite the revision referenced by the current manifest.
"""
import gzip
import hashlib
import json
import re
import time

LEGACY_MANIFEST = "cube_month_manifest"
MANIFEST = "cube_primary_manifest"
PENDING = "cube_primary_pending"
MAX_VALUE = 25 * 1024 * 1024

def encode(value):
    return gzip.compress(json.dumps(value,ensure_ascii=False,separators=(",",":")).encode(),compresslevel=6,mtime=0)

def decode(raw):
    if raw is None:
        raise RuntimeError("Missing cube storage value")
    return json.loads(gzip.decompress(raw) if raw[:2]==b"\x1f\x8b" else raw)

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def manifest(kv):
    raw=kv._get_bytes(MANIFEST)
    if raw is not None:
        m=decode(raw)
        if m.get("primary") is True:return m
        if m.get("primary") is not False:raise RuntimeError("Invalid primary marker")
    status=kv._get_bytes("status")
    if status is not None and decode(status).get("cube_storage")=="monthly-primary-v1":
        raise RuntimeError("Primary manifest is unavailable; refusing stale legacy cube")
    raw=kv._get_bytes(LEGACY_MANIFEST)
    return decode(raw) if raw is not None else {}

def primary(m):
    return m.get("primary") is True

def split(cube):
    if not isinstance(cube,dict) or not isinstance(cube.get("days"),dict):
        raise ValueError("Invalid analytics cube")
    groups={}
    for day,value in cube["days"].items():
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day):
            raise ValueError("Invalid day")
        groups.setdefault(day[:7],{})[day]=value
    if not groups:
        raise ValueError("Refusing to publish empty history")
    return {k:v for k,v in cube.items() if k!="days"}, {m:encode({"days":days}) for m,days in sorted(groups.items())}

def read(kv,m,check_generation=True):
    if m.get("v")!=1 or not primary(m):
        raise ValueError("Invalid primary manifest")
    if check_generation:
        status=decode(kv._get_bytes("status"))
        if status.get("quality")!="error" and status.get("last_run")!=m.get("generated"):
            raise RuntimeError("Analytics/status revision mismatch")
    days={}
    for month,meta in sorted(m["months"].items()):
        if not re.fullmatch(r"\d{4}-\d{2}",month) or meta["key"] not in (f"cube-month:{month}:a",f"cube-month:{month}:b"):
            raise ValueError("Invalid month storage key")
        raw=kv._get_bytes(meta["key"])
        if raw is None or digest(raw)!=meta["sha256"] or len(raw)!=meta["bytes"]:
            raise RuntimeError("Missing or damaged monthly history: "+month)
        part=decode(raw)["days"]
        if any(not d.startswith(month+"-") for d in part) or set(days).intersection(part):
            raise ValueError("Invalid monthly day inventory")
        if len(part)!=meta["days"]:
            raise ValueError("Monthly day count mismatch")
        days.update(part)
    if sorted(days)!=m["dates"] or set(m["day_order"])!=set(days) or len(m["day_order"])!=len(days):
        raise RuntimeError("Incomplete primary history")
    return {**m["extra"],"days":{d:days[d] for d in m["day_order"]}}

def verify(kv,key,expected):
    for delay in (1,2,4,8,15,30,30):
        if kv._get_bytes(key)==expected:
            return
        time.sleep(delay)
    if kv._get_bytes(key)!=expected:
        raise RuntimeError("Unverified KV write: "+key)

def stage(kv,cube,generated,prior):
    extra,parts=split(cube)
    old_dates=set(prior.get("dates",[]))
    if not old_dates.issubset(cube["days"]):
        raise RuntimeError("History day loss: refusing to publish")
    if primary(prior) and generated<prior["generated"]:
        raise RuntimeError("Refusing older generation")
    meta={}
    for month,raw in parts.items():
        if len(raw)>MAX_VALUE:
            raise RuntimeError("Month exceeds KV limit: "+month)
        old=prior.get("months",{}).get(month,{})
        sha=digest(raw)
        allowed=(f"cube-month:{month}:a",f"cube-month:{month}:b")
        if primary(prior) and old.get("sha256")==sha and old.get("key") in allowed:
            key=old["key"]
            if kv._get_bytes(key)!=raw:
                raise RuntimeError("Unchanged month failed readback: "+month)
        else:
            key=allowed[1] if old.get("key")==allowed[0] else allowed[0]
            if kv._get_bytes(key)!=raw:
                kv.put_bytes(key,raw)
                verify(kv,key,raw)
        dates=sorted(decode(raw)["days"])
        meta[month]={"key":key,"sha256":sha,"bytes":len(raw),"days":len(dates),"first":dates[0],"last":dates[-1]}
    dates=sorted(cube["days"])
    m={"v":1,"primary":True,"generated":generated,"dates":dates,"day_order":list(cube["days"]),
       "first_full":next((d for d in dates if len(cube["days"][d].get("runs",[]))>=10),None),
       "extra":extra,"months":meta}
    if read(kv,m,check_generation=False)!=cube:
        raise RuntimeError("Reassembly differs from source")
    return m

def commit(kv,m,prior):
    # No automatic fallback to the frozen legacy file once primary is active.
    current=manifest(kv)
    if primary(prior) and current!=prior or not primary(prior) and primary(current):
        raise RuntimeError("Primary manifest changed during staging")
    raw=encode(m)
    if len(raw)>MAX_VALUE:
        raise RuntimeError("Manifest exceeds KV value limit")
    kv.put_bytes(MANIFEST,raw)
    verify(kv,MANIFEST,raw)
    return sum(x["bytes"] for x in m["months"].values())

def write(kv,cube,generated):
    prior=manifest(kv)
    if not primary(prior):
        return kv.put_json("cube",cube)
    return commit(kv,stage(kv,cube,generated,prior),prior)

def prepare(kv,cube,generated,prior):
    m=stage(kv,cube,generated,prior)
    journal=encode({"v":1,"prior_generated":prior["generated"],"candidate":m})
    kv.put_bytes(PENDING,journal)
    verify(kv,PENDING,journal)
    return m

def load_for_collection(kv,state):
    """Recover a verified staged month revision only if durable counter state advanced.

    If state never advanced, ignore the abandoned staged revision. Never guess.
    A collector holds the same GitHub concurrency lock as activation.
    """
    current=manifest(kv)
    if not primary(current):
        raw=kv._get_bytes("cube")
        return decode(raw) if raw else {"days":{}}
    generated=state.get("last_run")
    if generated==current["generated"]:
        return read(kv,current,False)
    pending=kv._get_bytes(PENDING)
    if pending is None:
        raise RuntimeError("Counter state and primary history disagree; missing verified journal")
    journal=decode(pending)
    candidate=journal.get("candidate",{})
    if journal.get("v")!=1 or journal.get("prior_generated")!=current["generated"] or candidate.get("generated")!=generated or not primary(candidate) or generated<=current["generated"]:
        raise RuntimeError("Counter state and primary history disagree; journal does not match")
    cube=read(kv,candidate,False)
    commit(kv,candidate,current)
    return cube
