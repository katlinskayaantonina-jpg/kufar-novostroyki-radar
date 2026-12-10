import json,time
import cube_storage as cs

def consistent_legacy(kv,attempts=16):
    """Wait for all parts of one completed collection, including cube run marker."""
    for attempt in range(attempts):
        data={name:kv._get_bytes(name) for name in ("status","state","catalog","cube","fast")}
        if all(data.values()):
            status=cs.decode(data["status"]);state=cs.decode(data["state"])
            catalog=cs.decode(data["catalog"]);cube=cs.decode(data["cube"])
            latest=max((t for d in cube["days"].values() for t in d.get("runs",[]) if isinstance(t,(int,float))),default=0)
            marks=[status.get("last_run"),state.get("last_run"),catalog.get("generated"),latest]
            print(json.dumps({"consistency_attempt":attempt+1,"generations":marks,"quality":status.get("quality")}),flush=True)
            if status.get("quality")!="error" and marks[0] and len(set(marks))==1 and kv._get_bytes("status")==data["status"]:
                return data
        time.sleep(10)
    raise RuntimeError("No matching complete legacy generation; source untouched")

def latest_run(cube):
    return max((t for d in cube["days"].values() for t in d.get("runs",[]) if isinstance(t,(int,float))),default=0)

def verify_primary(kv,attempts=16):
    """Read-only proof of a coherent committed month revision, without legacy downgrade."""
    for attempt in range(attempts):
        try:
            manifest=cs.manifest(kv)
            if not cs.primary(manifest):
                raise RuntimeError("Primary not yet visible")
            before=kv._get_bytes("status")
            status=cs.decode(before)
            state=cs.decode(kv._get_bytes("state"))
            catalog=cs.decode(kv._get_bytes("catalog"))
            cube=cs.read(kv,manifest,False)
            marks=[status.get("last_run"),state.get("last_run"),catalog.get("generated"),manifest["generated"],latest_run(cube)]
            if status.get("quality")=="error" or not marks[0] or len(set(marks))!=1 or kv._get_bytes("status")!=before or cs.manifest(kv)!=manifest:
                raise RuntimeError("Primary generation is not coherent yet")
            legacy_raw=kv._get_bytes("cube")
            legacy=cs.decode(legacy_raw)
            legacy_run=latest_run(legacy)
            if not set(legacy["days"]).issubset(cube["days"]) or legacy_run>marks[0]:
                raise RuntimeError("Primary history is missing legacy days")
            # A day alone is not proof of retention: each pre-cutover run must remain.
            legacy_count=0;run_count=0
            for day,old in legacy["days"].items():
                old_runs=old.get("runs",[])
                current_runs=cube["days"][day].get("runs",[])
                if not set(old_runs).issubset(current_runs):
                    raise RuntimeError("Primary history lost pre-cutover observations")
                legacy_count+=len(old_runs)
            run_count=sum(len(d.get("runs",[])) for d in cube["days"].values())
            if run_count<legacy_count:raise RuntimeError("Run count decreased")
            return {"verified":True,"legacy_runs":legacy_count,"primary_runs":run_count,"new_runs":run_count-legacy_count,"primary":True,"generated":marks[0],"last_cube_run":marks[-1],
                    "legacy_last_run":legacy_run,"legacy_sha256":cs.digest(legacy_raw),
                    "advanced_past_legacy":marks[0]>legacy_run,"days":len(cube["days"]),
                    "months":len(manifest["months"]),"monthly_bytes":sum(x["bytes"] for x in manifest["months"].values()),
                    "largest_month_bytes":max(x["bytes"] for x in manifest["months"].values()),
                    "source_writes":0,"deleted_keys":0}
        except (RuntimeError,ValueError,TypeError,KeyError):
            if attempt==attempts-1:raise RuntimeError("No coherent committed primary generation") from None
            time.sleep(10)
