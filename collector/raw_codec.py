"""Lossless raw history codec; no storage side effects."""
FORMAT = "raw-index-v1"

def pack(rows):
    groups = {}
    previous = {}
    for i, (aid, ts, v, p) in enumerate(rows):
        pair = (v, p)
        g = groups.setdefault(aid, [])
        g.append([i, ts] if aid in previous and previous[aid] == pair else [i, ts, v, p])
        previous[aid] = pair
    return {"format": FORMAT, "count": len(rows), "groups": groups}

def unpack(obj):
    if isinstance(obj, list):
        return obj
    if not isinstance(obj, dict) or obj.get("format") != FORMAT:
        raise ValueError("Unknown raw history format")
    n = obj["count"]
    if type(n) is not int or n < 0:
        raise ValueError("Invalid count")
    groups = obj["groups"]
    if sum(map(len, groups.values())) != n:
        raise ValueError("Invalid group count")
    rows = [None] * n
    for aid, group in groups.items():
        previous = None
        for row in group:
            if len(row) not in (2, 4):
                raise ValueError("Invalid row")
            i, ts = row[:2]
            if type(i) is not int or not 0 <= i < n or rows[i] is not None:
                raise ValueError("Invalid or duplicate index")
            if len(row) == 4:
                previous = row[2:]
            if previous is None:
                raise ValueError("Missing baseline")
            rows[i] = [aid, ts, *previous]
    if any(r is None for r in rows):
        raise ValueError("Missing row")
    return rows
