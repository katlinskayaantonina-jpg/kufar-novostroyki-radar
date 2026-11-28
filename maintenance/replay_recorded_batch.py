"""Replay a recorded batch using its original collector, without contacting Kufar."""
import gzip
import inspect
import json
import textwrap
from pathlib import Path

import radar
from kv import KV

def read(folder, name):
    return json.loads(gzip.decompress(Path(folder, name).read_bytes()))

before = read("before", "state")
after = read("partial", "state")
ts = after["last_run"]
assert (before["last_run"], ts) == (1795899645, 1795906039)
kv = KV()
cube = kv.get_json("cube")
runs = cube["days"][radar.day_key(ts)]["runs"]
if ts in runs:
    assert runs.count(ts) == 1
    print("Partial batch already present once")
    raise SystemExit(0)
# Verify all newer data is visible before changing the report.
assert kv.get_json("state")["last_run"] == max([ts, *runs])
snapshot = kv.get_bytes("cube")
assert kv.get_json("cube")==cube
kv.put_bytes("backup/nov29/before-partial-replay", snapshot)
seen = {k:{**s,"unp":s["c"]} for k,s in after["ads"].items() if s.get("ls")==ts}
results = [(aid,v,p,time) for aid,time,v,p in read("partial","raw_2026-11-29") if ts <= time < ts+561]
assert (len(seen), len(results), len({r[0] for r in results})) == (7694,379,379)
src = inspect.getsource(radar.main)
env = {**vars(radar),"cube":cube,"run_ts":ts,"current":seen,"ads_state":before["ads"],
       "profiles":before["profiles"],"prev_max_id":before["max_id"],"bootstrap":False,
       "unp_to_company":{s["c"]:s["c"] for s in seen.values()},
       "ad_profile":{k:s.get("pid") for k,s in seen.items()},
       "district_complete":True,"full_feeds":False,"feed_ok":True,"results":results}
def section(start, end):
    exec(textwrap.dedent(src[src.index(start):src.index(end,src.index(start))]),env)
section("    events: list", "    # --- 4.")
assert len(env["events"])==9
section('    days = cube["days"]','    cutoff_day =')
for aid,_,_,_ in results:
    assert all(env["ads_state"][aid].get(k)==after["ads"][aid].get(k) for k in ("v","p","m"))
assert all(s.get("act")==after["ads"][k].get("act") for k,s in env["ads_state"].items() if k in after["ads"])
assert cube["days"][radar.day_key(ts)]["runs"].count(ts)==1
cube["days"][radar.day_key(ts)]["runs"].sort()
kv.put_json("cube",cube)
print("Restored recorded partial batch",ts,"measurements",len(results),"events",len(env["events"]))
