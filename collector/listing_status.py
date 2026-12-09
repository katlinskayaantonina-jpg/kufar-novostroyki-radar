"""Conservative read-only listing status verification; no history is deleted."""
from __future__ import annotations

import re
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import requests

STALE_SECONDS = 90 * 60
DETAIL_LIMIT = 1
DETAIL_BUDGET_SECONDS = 90
DETAIL_RECHECK_SECONDS = 6 * 3600
DETAIL_MIN_INTERVAL = 30 * 60
DETAIL_BLOCK_PAUSE = 6 * 3600
DETAIL_UNCERTAIN_PAUSE = 2 * 3600
DETAIL_REQUEST_GAP = 10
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
        outcome = detail_observation(ad_id, r)
        if outcome == "blocked":
            raw = r.headers.get("Retry-After", "").strip()
            try:
                retry = int(raw) if raw.isdigit() else int(parsedate_to_datetime(raw).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                retry = 0
            return ("blocked", max(0, retry))
        return outcome
    except requests.RequestException:
        return "unknown"


def detail_pause_until(previous, state):
    until = max(int(previous.get("status_detail_pause_until") or 0),
                int(state.get("status_detail_pause_until") or 0))
    stats = previous.get("stats") or {}
    if stats.get("status_detail_blocked") or stats.get("status_detail_control_blocked"):
        until = max(until, int(previous.get("last_run") or 0) + DETAIL_BLOCK_PAUSE)
    return until


def next_detail_pause(now, stats):
    if stats.get("status_detail_blocked") or stats.get("status_detail_control_blocked"):
        return now + max(DETAIL_BLOCK_PAUSE, int(stats.get("status_detail_retry_after_seconds") or 0))
    if stats.get("status_detail_control_failed") or stats.get("status_detail_unknown"):
        return now + DETAIL_UNCERTAIN_PAUSE
    return now + DETAIL_MIN_INTERVAL if stats.get("status_detail_requests") else 0


def probe_missing_details(candidates, controls, now, *, headers, stats,
                          reader=read_detail, limit=DETAIL_LIMIT, budget=DETAIL_BUDGET_SECONDS,
                          sleeper=time.sleep):
    """One suspect at most, sequential requests, no retries. Stop on restrictions."""
    deadline = time.monotonic() + budget
    ids = sorted((aid for aid, s in candidates.items()
                  if not s.get("direct_checked_at") or now - int(s["direct_checked_at"]) >= DETAIL_RECHECK_SECONDS),
                 key=lambda aid: (int(candidates[aid].get("direct_checked_at") or 0),
                                  -int(candidates[aid].get("miss") or 0),
                                  int(candidates[aid].get("ls") or 0), aid))[:min(DETAIL_LIMIT, max(0, limit))]
    if not ids or not controls:
        return []

    def observe(aid):
        if stats.get("status_detail_requests"):
            if time.monotonic() + DETAIL_REQUEST_GAP >= deadline:
                return "unknown"
            sleeper(DETAIL_REQUEST_GAP)
        if time.monotonic() >= deadline:
            return "unknown"
        stats["status_detail_requests"] += 1
        result = reader(aid, headers)
        if isinstance(result, tuple):
            outcome, retry = result
            stats["status_detail_retry_after_seconds"] = max(
                stats.get("status_detail_retry_after_seconds", 0), int(retry or 0))
            return outcome
        return result

    control = controls[0]
    outcome = observe(control)
    if outcome == "blocked":
        stats["status_detail_control_blocked"] += 1
        return []
    if outcome != "present":
        stats["status_detail_control_failed"] += 1
        return []

    aid = ids[0]
    outcome = observe(aid)
    stats["status_detail_attempted"] += 1
    if outcome == "blocked":
        stats["status_detail_blocked"] += 1
        return []
    if outcome == "missing":
        after = observe(control)
        if after == "blocked":
            stats["status_detail_control_blocked"] += 1
            return []
        if after != "present":
            stats["status_detail_control_failed"] += 1
            return []
    candidates[aid]["direct_checked_at"] = now
    candidates[aid]["direct_status"] = outcome
    stats["status_detail_" + outcome] += 1
    return [aid] if outcome == "missing" else []
