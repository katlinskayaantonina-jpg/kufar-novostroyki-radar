"""Quota-aware primary storage: 16 independently compressed logical parts.

Pack multiple logical parts into physical KV values to avoid 48 writes per run.
Exact JSON bytes and ordering survive a round trip, including non-ASCII text.
Old monolithic keys remain untouched. Two alternating slots protect the current
revision until every new pack has been independently read back.
"""
import gzip
import json
import re
import hashlib
import cube_storage as cs

NAMES=("state","catalog","fast")
GEN={"state":"last_run","catalog":"generated","fast":"updated"}
MODE="partition-mode-v2"
FORMAT="packed16-v2"
PARTS=16
PACK_LIMIT=12*1024*1024
MAX_PACKS=4

def raw_get(kv,key):
    return getattr(kv,"_raw_get_bytes",kv._get_bytes)(key)

def enabled(kv):
    raw=raw_get(kv,MODE)
    mode=cs.decode(raw) if raw is not None else None
    if mode=={"primary":True,"format":FORMAT}:return True
    if mode is None or mode=={"primary":False,"format":FORMAT}:
        status=raw_get(kv,"status")
        if status is not None and cs.decode(status).get("partition_storage")==FORMAT:
            raise RuntimeError("Primary partition marker unavailable; refusing frozen legacy data")
        return False
    raise RuntimeError("Invalid partition primary marker")

def key_for(name):
    if name not in NAMES:raise ValueError("Invalid dataset")
    return "partition-manifest-v2:"+name

def manifest(kv,name):
    raw=raw_get(kv,key_for(name))
    return cs.decode(raw) if raw is not None else None

def build(value,limit=PACK_LIMIT):
    if not isinstance(value,dict) or not isinstance(value.get("ads"),dict):
        raise ValueError("Invalid dataset")
    raw=json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()
    pieces=[gzip.compress(raw[len(raw)*i//PARTS:len(raw)*(i+1)//PARTS],compresslevel=6,mtime=0) for i in range(PARTS)]
    packs=[]; group=[]; length=0
    for part in pieces:
        if len(part)>limit:raise RuntimeError("Logical part exceeds safe pack limit")
        if group and length+len(part)>limit:
            packs.append(group);group=[];length=0
        group.append(part);length+=len(part)
    if group:packs.append(group)
    if len(packs)>MAX_PACKS:raise RuntimeError("Pack count exceeds free-tier safety budget")
    return raw,packs

def read_bytes(kv,name,m=None,verify_raw=True):
    m=manifest(kv,name) if m is None else m
    if not isinstance(m,dict) or m.get("format")!=FORMAT or m.get("name")!=name or m.get("slot") not in ("a","b"):
        raise RuntimeError("Missing or invalid primary partition manifest")
    packs=m.get("packs")
    if not isinstance(packs,list) or not 1<=len(packs)<=MAX_PACKS:raise RuntimeError("Invalid pack inventory")
    all_bytes=[];count=0
    for i,meta in enumerate(packs):
        k=f"partition-pack-v2:{name}:{m['slot']}:{i}"
        if meta["key"]!=k:raise RuntimeError("Invalid pack key")
        data=raw_get(kv,k)
        if data is None or len(data)!=meta["bytes"] or len(data)>PACK_LIMIT or cs.digest(data)!=meta["sha256"]:
            raise RuntimeError("Missing or damaged pack: "+name)
        offset=0
        for p in meta["parts"]:
            n=p["bytes"]
            if not isinstance(n,int) or n<=0 or offset+n>len(data) or cs.digest(data[offset:offset+n])!=p["sha256"]:
                raise RuntimeError("Damaged logical part")
            offset+=n;count+=1
        if offset!=len(data):raise RuntimeError("Pack inventory mismatch")
        all_bytes.append(data)
    if count!=PARTS:raise RuntimeError("Missing logical parts")
    result=b"".join(all_bytes)
    if verify_raw:
        raw=gzip.decompress(result)
        if len(raw)!=m["raw_bytes"] or cs.digest(raw)!=m["raw_sha256"]:
            raise RuntimeError("Reconstructed source checksum mismatch")
    return result

def stage(kv,name,value,prior=None):
    if name not in NAMES:raise ValueError("Invalid dataset")
    gen=value.get(GEN[name])
    if not isinstance(gen,int) or gen<=0:raise ValueError("Invalid dataset generation")
    if prior:
        old=cs.decode(read_bytes(kv,name,prior))
        if gen<prior["generated"] or not set(old["ads"]).issubset(value["ads"]):
            raise RuntimeError("Refusing older generation or lost identities")
    raw,groups=build(value)
    if prior and prior["raw_sha256"]==cs.digest(raw):
        return prior
    slot="b" if prior and prior["slot"]=="a" else "a"
    packs=[]
    for i,group in enumerate(groups):
        k=f"partition-pack-v2:{name}:{slot}:{i}"
        data=b"".join(group)
        if raw_get(kv,k)!=data:
            kv.put_bytes(k,data)
            cs.verify(kv,k,data)
        packs.append({"key":k,"bytes":len(data),"sha256":cs.digest(data),"parts":[{"bytes":len(p),"sha256":cs.digest(p)} for p in group]})
    m={"format":FORMAT,"name":name,"slot":slot,"generated":gen,"records":len(value["ads"]),"raw_bytes":len(raw),"raw_sha256":cs.digest(raw),"packs":packs}
    restored=read_bytes(kv,name,m)
    # Compare exact serialized bytes, not Python-only representations (e.g. polygon tuples).
    # The legacy JSON writer also normalizes tuples and numeric dictionary keys.
    if gzip.decompress(restored)!=raw:
        raise RuntimeError("Reconstruction differs from source")
    return m

def publish(kv,name,m,prior):
    if manifest(kv,name)!=prior:raise RuntimeError("Partition manifest changed while staging")
    if m!=prior:
        encoded=cs.encode(m)
        kv.put_bytes(key_for(name),encoded)
        cs.verify(kv,key_for(name),encoded)
    return sum(x["bytes"] for x in m["packs"])

def write(kv,name,value):
    prior=manifest(kv,name)
    if prior is None:raise RuntimeError("Primary manifest missing")
    return publish(kv,name,stage(kv,name,value,prior),prior)
