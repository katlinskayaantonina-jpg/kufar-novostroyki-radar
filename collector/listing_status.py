"""Conservative read-only listing status verification; no history is deleted."""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

STALE_SECONDS = 90 * 60
DETAIL_LIMIT = 60
DETAIL_BUDGET_SECONDS = 90
DETAIL_RECHECK_SECONDS = 30 * 60
DETAIL_WORKERS = 4
HOST = "re.kufar.by"


def observe_absence(state, now, *, covered, seen_elsewhere=False):
    """Count absence only for a completely examined relevant source."""
    if seen_elsewhere:
        state.pop("miss", None)
    elif covered:
        state["miss"] = int(state.get("miss") or 0) + 1
    # Incomplete coverage neither confirms absence nor erases previous evidence.
    old = not state.get("ls") or now - int(state["ls"]) > STALE_SECONDS
    if state.get("miss") or old:
        state["suspect"] = 1
    else:
        state.pop("suspect", None)
    return bool(covered and not seen_elsewhere and int(state.get("miss") or 0) >= 2)


def confirm_missing(state, now, source):
    state["act"] = 0
    state["gone_at"] = now
    state["gone_source"] = source
    state.pop("suspect", None)


def detail_observation(ad_id, response):
    """A real listing-specific 404/410, not a redirect or a server/network error."""
    if not str(ad_id).isdigit():
        return "unknown"
    u = urlparse(response.url)
    code = response.status_code
    if u.scheme != "https" or u.hostname != HOST:
        return "unknown"
    if code in (403, 429):
        return "blocked"
    if code in (404, 410) and not response.history and u.path.rstrip("/") == f"/vi/{ad_id}":
        return "missing"
    if code == 200 and re.search(r"(?<!\d)" + re.escape(str(ad_id)) + r"(?!\d)", u.path):
        # Do not accept an explicit error heading as a positive control.
        headings = re.findall(r"<(?:title|h1|h2)\b[^>]*>(.*?)</(?:title|h1|h2)>", response.text, re.I | re.S)
        if any(re.search(r"объявление\s+(?:удалено|снято|не найдено|не существует|недоступно)", h, re.I) for h in headings):
            return "unknown"
        return "present"
    return "unknown"


def read_detail(ad_id, headers):
    if not str(ad_id).isdigit():
        return "unknown"
    try:
        r = requests.get(f"https://{HOST}/vi/{ad_id}",
                         headers={**headers, "Accept": "text/html,*/*"},
                         timeout=(4, 8), allow_redirects=True)
        return detail_observation(ad_id, r)
    except requests.RequestException:
        return "unknown"


def probe_missing_details(candidates, controls, now, *, headers, stats,
                          reader=read_detail, limit=DETAIL_LIMIT, budget=DETAIL_BUDGET_SECONDS):
    """Return only verified absences. A successful current listing brackets each batch.
    Rate limits or inaccessible controls suspend this extra check, never the main collection.
    Rotate the oldest unchecked suspects first; do not hammer the same page.
    """
    deadline = time.monotonic() + budget
    ids = sorted((aid for aid, s in candidates.items()
                  if now - int(s.get("direct_checked_at") or 0) >= DETAIL_RECHECK_SECONDS),
                 key=lambda aid: (int(candidates[aid].get("direct_checked_at") or 0),
                                  -int(candidates[aid].get("miss") or 0),
                                  int(candidates[aid].get("ls") or 0), aid))[:limit]
    if not ids:
        return []
    control = None
    for aid in controls:
        if time.monotonic() >= deadline:
            break
        outcome = reader(aid, headers)
        if outcome == "blocked":
            stats["status_detail_control_blocked"] += 1
            return []
        if outcome == "present":
            control = aid
            break
    if control is None:
        stats["status_detail_control_failed"] += 1
        return []
    outcomes = {}
    with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
        for i in range(0, len(ids), DETAIL_WORKERS):
            if time.monotonic() >= deadline:
                break
            batch = ids[i:i + DETAIL_WORKERS]
            results = list(pool.map(lambda aid: reader(aid, headers), batch))
            stats["status_detail_attempted"] += len(batch)
            if "blocked" in results:
                stats["status_detail_blocked"] += 1
                # Discard this batch and previous negative observations if access changed.
                return []
            outcomes.update(zip(batch, results))
    if not outcomes:
        return []
    if reader(control, headers) != "present":
        stats["status_detail_control_failed"] += 1
        return []
    removed = []
    for aid, outcome in outcomes.items():
        candidates[aid]["direct_checked_at"] = now
        candidates[aid]["direct_status"] = outcome
        stats["status_detail_" + outcome] += 1
        if outcome == "missing":
            removed.append(aid)
    return removed
