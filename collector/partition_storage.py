"""Verified bounded partitions for state, catalog and fast. No activation by import."""
import hashlib
import re
import cube_storage as cs

NAMES = ("state", "catalog", "fast")
BUCKETS = "0123456789abcdef"

def split(value):
    if not isinstance(value, dict) or not isinstance(value.get("ads"), dict):
        raise ValueError("Invalid dataset")
    groups = {b: {} for b in BUCKETS}
    for aid, record in value["ads"].items():
        if not isinstance(aid, str):
            raise ValueError("Invalid listing identity")
        groups[hashlib.sha256(aid.encode()).hexdigest()[0]][aid] = record
    return {k:v for k,v in value.items() if k != "ads"}, list(value["ads"]), {b:cs.encode({"ads":g}) for b,g in groups.items()}

def rebuild(manifest, read):
    if manifest.get("v") != 1 or manifest.get("name") not in NAMES:
        raise ValueError("Invalid partition manifest")
    name = manifest["name"]
    if set(manifest["parts"]) != set(BUCKETS):
        raise ValueError("Incomplete partition inventory")
    ads = {}
    for b in BUCKETS:
        meta = manifest["parts"][b]
        if meta["key"] not in (f"partition:{name}:{b}:a", f"partition:{name}:{b}:b"):
            raise ValueError("Invalid partition key")
        raw = read(meta["key"])
        if raw is None or len(raw) != meta["bytes"] or cs.digest(raw) != meta["sha256"]:
            raise RuntimeError("Missing or damaged partition")
        group = cs.decode(raw)["ads"]
        for aid, value in group.items():
            if aid in ads or hashlib.sha256(aid.encode()).hexdigest()[0] != b:
                raise ValueError("Invalid partition identity")
            ads[aid] = value
    order = manifest["order"]
    if len(order) != len(ads) or set(order) != set(ads) or "ads" in manifest["extras"]:
        raise ValueError("Invalid listing inventory")
    return {**manifest["extras"], "ads":{aid:ads[aid] for aid in order}}

def stage(kv, name, value, prior=None):
    if name not in NAMES:
        raise ValueError("Invalid dataset name")
    prior = prior or {}
    extras, order, pieces = split(value)
    if not set(prior.get("order", [])).issubset(order):
        raise RuntimeError("Refusing to lose listing identities")
    meta = {}
    for b, raw in pieces.items():
        if len(raw) > cs.MAX_VALUE:
            raise RuntimeError("Partition exceeds KV limit")
        old = prior.get("parts", {}).get(b, {})
        a, z = f"partition:{name}:{b}:a", f"partition:{name}:{b}:b"
        key = old.get("key") if old.get("sha256") == cs.digest(raw) and old.get("key") in (a,z) else (z if old.get("key") == a else a)
        if kv._get_bytes(key) != raw:
            if key == old.get("key"):
                raise RuntimeError("Existing partition damaged")
            kv.put_bytes(key,raw)
            cs.verify(kv,key,raw)
        meta[b] = {"key":key,"bytes":len(raw),"sha256":cs.digest(raw)}
    manifest = {"v":1,"name":name,"extras":extras,"order":order,"parts":meta}
    if len(cs.encode(manifest)) > cs.MAX_VALUE:
        raise RuntimeError("Manifest exceeds KV limit")
    restored = rebuild(manifest,kv._get_bytes)
    if restored != value or list(restored["ads"]) != order:
        raise RuntimeError("Reconstruction differs from source")
    return manifest
