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
