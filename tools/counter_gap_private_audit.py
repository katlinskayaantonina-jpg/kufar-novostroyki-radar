"""Read-only detailed counter audit. Names and IDs are encrypted before leaving the runner."""
import json
import sys
from collections import Counter, defaultdict
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collector"))
from kv import KV
from crypto import encrypt, decrypt

TZ = timezone(timedelta(hours=3))
def stamp(ts):
    return datetime.fromtimestamp(ts, TZ).strftime("%d.%m %H:%M:%S")

def age_bucket(ts, at):
    if not ts or ts > at:
        return "unknown"
    hours = (at - ts) / 3600
    return "<1h" if hours < 1 else "1-6h" if hours < 6 else "6-24h" if hours < 24 else "1-2d" if hours < 48 else "2-7d" if hours < 168 else "7d+"

def out(key, value):
    print(key + " " + json.dumps(value, ensure_ascii=False, sort_keys=True), flush=True)

def main():
    # Locate the existing namespace, never create a new one.
    import os, requests
    from kv import clean_token, API, NAMESPACE_TITLE
    account = os.environ['CLOUDFLARE_ACCOUNT_ID'].strip()
    token = clean_token(os.environ['CLOUDFLARE_API_TOKEN'])
    response = requests.get(f'{API}/accounts/{account}/storage/kv/namespaces', params={'per_page':100}, headers={'Authorization':f'Bearer {token}'}, timeout=30)
    response.raise_for_status()
    found=[x['id'] for x in response.json().get('result',[]) if x.get('title')==NAMESPACE_TITLE]
    if len(found)!=1:
        raise RuntimeError('Existing radar namespace not confirmed')
    kv = KV(namespace_id=found[0])
    before = kv.get_json("status") or {}
    state = kv.get_json("state") or {}
    cube = kv.get_json("cube") or {}
    now = before.get("last_run")
    if not now or state.get("last_run") != now:
        raise RuntimeError("State and status are from different runs")
    day = datetime.fromtimestamp(now, TZ).strftime("%Y-%m-%d")
    days = cube.get("days", {})
    d = days.get(day, {})
    runs = sorted(set(int(x) for x in d.get("runs", []) if int(x) <= now))
    if not runs or runs[-1] != now:
        raise RuntimeError("Cube and status are from different runs")
    raw = kv.get_json("raw:" + day, []) or []
    catalog = kv.get_json("catalog") or {}
    if catalog.get("generated") != now:
        raise RuntimeError("Catalog and status are from different runs")
    after = kv.get_json("status") or {}
    if after.get("last_run") != now:
        raise RuntimeError("Collection completed during audit; do not compare inconsistent data")
    windows = {}
    counts = {}
    for i, start in enumerate(runs):
        end = runs[i+1] if i+1 < len(runs) else now + int(before.get("duration_s") or 0) + 2
        rows = [r for r in raw if start <= r[1] < end]
        windows[start] = set(str(r[0]) for r in rows)
        counts[start] = len(rows)
    actual = windows[now]
    stats = before.get("stats", {})
    expected = stats.get("measure_hot", 0) + stats.get("measure_cold", 0)
    measured = stats.get("measured_ok", 0)
    if len(actual) != measured or counts[now] != measured:
        raise RuntimeError("Raw measurement count does not match latest collection")
    ads = state["ads"]
    active = {aid:s for aid,s in ads.items() if s.get("act")}
    # The last measurement timestamp did not advance for missing samples.
    # The hot predicate for a missing sample is unchanged by the measurement.
    hot = lambda s,t: bool((s.get("lt") and t-s["lt"]<7*86400) or
         (s.get("lt0") and t-s["lt0"]<2*86400) or
         s.get("hl") or s.get("pp") or s.get("rb") or not s.get("m"))
    candidates = {aid for aid,s in active.items() if aid not in actual and hot(s,now)}
    cold_count = stats.get("measure_cold",0)
    if cold_count and cold_count < 1800:
        candidates |= {aid for aid,s in active.items() if aid not in actual and not hot(s,now)
                       and now-(s.get("m") or 0)>=6*3600}
    exact = len(candidates)==expected-measured and cold_count<1800
    if not exact or not before.get("inventory_complete"):
        raise RuntimeError("Cannot reconstruct exact missing set; report withheld")
    if int(before.get("counter_unavailable") or 0) != len(candidates) or int(before.get("counter_failed") or 0):
        raise RuntimeError("Latest gaps are not exclusively confirmed empty responses")
    missing = candidates
    out("LATEST", {"run":stamp(now), "expected":expected,"measured":measured,
          "reported_missing":expected-measured,"reconstructed_missing":len(missing),
          "exact":exact,"hot":stats.get("measure_hot"),"cold":cold_count,
          "empty_map":stats.get("counter_empty_map"),"counter_failed":before.get("counter_failed"),
          "inventory_complete":before.get("inventory_complete")})
    def summary(ids):
        vals=[active[x] for x in ids]
        return {"count":len(vals), "never_measured":sum(not s.get("m") for s in vals),
            "previous_measurement":sum(bool(s.get("m")) for s in vals),
            "previous_positive_views":sum((s.get("v") or 0)>0 for s in vals),
            "previous_positive_phones":sum((s.get("p") or 0)>0 for s in vals),
            "seen_this_run":sum(s.get("ls")==now for s in vals),
            "missed_inventory":sum(s.get("ls")!=now for s in vals),
            "listing_age":dict(Counter(age_bucket(s.get("lt"),now) for s in vals)),
            "original_age":dict(Counter(age_bucket(s.get("lt0"),now) for s in vals)),
            "last_measurement_age":dict(Counter(age_bucket(s.get("m"),now) for s in vals)),
            "paid_promotion":sum(bool(s.get("hl") or s.get("pp") or s.get("rb")) for s in vals),
            "profiles":len({s.get("pid") for s in vals if s.get("pid")}),
            "companies":len({s.get("c") for s in vals if s.get("c")})}
    out("MISSING_PROFILE",summary(missing))
    # Past eligible sets were not recorded. Restrict comparison to a conservative
    # cohort continuously active and guaranteed to be hot by listing age.
    selected=runs[-6:]
    first=selected[0]
    changed={str(e[1]) for e in d.get("ev",[]) if len(e)>=3 and first<=e[0]<=now and e[2] in ("new","back","gone","raise")}
    stable={aid for aid,s in active.items() if aid not in changed and s.get("ls")==now
          and s.get("fs") and s["fs"]<first and
          ((s.get("lt") and s["lt"]<first and now-s["lt"]<7*86400) or
           (s.get("lt0") and s["lt0"]<first and now-s["lt0"]<2*86400))}
    misssets={t:stable-windows[t] for t in selected}
    for i,t in enumerate(selected):
        m=misssets[t]
        prev=misssets[selected[i-1]] if i else set()
        out("RUN",{"time":stamp(t),"raw_measurements":len(windows[t]),"stable_cohort":len(stable),
            "missing_stable":len(m),"same_as_previous":len(m&prev) if i else None,
            "newly_missing_stable":len(m-prev) if i else None,"recovered_stable":len(prev-m) if i else None,
            "also_missing_latest":len(m&missing)})
    persistent=set.intersection(*(misssets[t] for t in selected))
    out("COMPARE",{"runs":len(selected),"stable_cohort":len(stable),
          "latest_missing_in_stable":len(missing&stable),
          "persistent_all_runs":len(persistent),
          "latest_missing_previously_measured_today":len(missing & set.union(set(),*(windows[t] for t in runs[:-1]))),
          "latest_missing_no_success_today":len(missing-set.union(set(),*(windows[t] for t in runs[:-1]))),
          "outside_stable_cohort":len(missing-stable)})
    out("PERSISTENT_PROFILE",summary(persistent))
    report = detailed_report(active, state.get("profiles", {}), catalog.get("companies", {}), now, missing, actual, persistent, windows, selected, stable, before)
    secret = os.environ.get("RADAR_KEY", "").strip()
    if not secret:
        raise RuntimeError("Missing encryption key")
    payload = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    encrypted = encrypt(payload, secret)
    if decrypt(encrypted, secret) != payload:
        raise RuntimeError("Encryption round trip failed")
    path = Path("out-counter-gap/report.enc")
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(encrypted)
    out("PRIVATE_REPORT", {"encrypted": True, "profiles": len(report["profiles"]), "missing": len(report["ads"])})
    out("ANONYMOUS_PROFILE_COUNTS", [{"group": i+1, **{k: row[k] for k in ("missing", "measured", "attempted", "never_measured", "persistent")}} for i,row in enumerate(report["profiles"])])

def detailed_report(active, profiles, companies, now, missing, actual, persistent, windows, selected, stable, status):
    if missing & actual or not (missing | actual) <= active.keys():
        raise RuntimeError("Invalid sample sets")
    def group(s):
        return (str(s.get("c") or ""), str(s.get("pid") or ""))
    def identity(s):
        c, pid = group(s)
        p = profiles.get(pid) or {}
        return {"company_code": c, "company": companies.get(c) or c, "profile_id": pid, "name": p.get("name") or s.get("cn") or "Не определён"}
    def date(ts):
        return datetime.fromtimestamp(ts, TZ).isoformat() if ts else None
    good_by = Counter(group(active[a]) for a in actual)
    bad_by = defaultdict(list)
    for aid in sorted(missing):
        bad_by[group(active[aid])].append(aid)
    groups = []
    for g, ids in sorted(bad_by.items(), key=lambda item: (-len(item[1]), item[0])):
        n = len(ids)
        good = good_by[g]
        groups.append({**identity(active[ids[0]]), "missing": n, "measured": good,
            "attempted": n+good, "missing_pct": round(100*n/(n+good), 2),
            "never_measured": sum(not active[a].get("m") for a in ids),
            "persistent": sum(a in persistent for a in ids)})
    rows = []
    for aid in sorted(missing, key=lambda a: (group(active[a]), a)):
        s = active[aid]
        rows.append({"ad_id": aid, **identity(s),
            "title": s.get("t"), "address": s.get("ad"), "rooms": s.get("r"),
            "area_m2": s.get("a"), "new_building": s.get("nw"),
            "published": date(s.get("lt0")), "listed": date(s.get("lt")),
            "first_seen": date(s.get("fs")), "last_seen": date(s.get("ls")),
            "last_success": date(s.get("m")), "last_views": s.get("v"),
            "last_phone_opens": s.get("p"), "promoted": bool(s.get("hl") or s.get("pp") or s.get("rb")),
            "stable_cohort": aid in stable, "persistent": aid in persistent,
            "observations_today": [{"run": date(t), "successful": aid in windows[t]} for t in selected]})
    return {"run": date(now), "scope": "exact latest missing set; history shows successful observations only, not historical eligibility",
        "expected": len(missing)+len(actual), "measured": len(actual), "missing": len(missing),
        "status": {"inventory_complete": status.get("inventory_complete"), "counter_failed": status.get("counter_failed")},
        "profiles": groups, "ads": rows}

def self_test():
    a = {"1": {"c":"x","pid":"p","m":0}, "2":{"c":"x","pid":"p","m":1}, "3":{"c":"y","pid":"q","m":2}}
    r = detailed_report(a, {"p":{"name":"PRIVATE_TEST"}}, {"x":"TEST_COMPANY"}, 100, {"1"}, {"2","3"}, {"1"}, {100:{"2","3"}}, [100], {"1","2"}, {})
    assert r["profiles"][0]["name"] == "PRIVATE_TEST" and r["profiles"][0]["company"] == "TEST_COMPANY"
    assert r["profiles"][0]["attempted"] == 2 and r["profiles"][0]["missing_pct"] == 50
    assert r["ads"][0]["last_success"] is None and r["ads"][0]["persistent"]
    assert r["ads"][0]["observations_today"][0]["successful"] is False
    payload=json.dumps(r).encode()
    encrypted=encrypt(payload, "test-only-random-key")
    assert b"PRIVATE_TEST" not in encrypted and decrypt(encrypted,"test-only-random-key")==payload
    print("Offline tests passed", flush=True)

if __name__=="__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        try:
            main()
        except Exception as exc:
            # Do not leak data or credentials in a public log.
            print("Audit stopped: " + type(exc).__name__, file=sys.stderr)
            sys.exit(1)
