"""Pure scheduling helpers. Minsk is UTC+3 year-round."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
MINSK=timezone(timedelta(hours=3))
def period_slots(ad, now, etagi):
    if ad.get("c") != etagi:
        return 16
    published=ad.get("lt0") or ad.get("fs")
    if not published or published>now:
        return 1
    age=(now-published)/86400
    return 1 if age<=7 else 2 if age<=14 else 3 if age<=30 else 4 if age<=90 else 8
def phase(aid, period):
    return int.from_bytes(sha256(str(aid).encode()).digest()[:8],"big")%period
def select(ads, now, etagi, attempts=None, boosts=None):
    boosts=boosts or {}
    attempts=attempts or {}
    local=datetime.fromtimestamp(now,MINSK)
    slot=local.hour*2+local.minute//30
    if 2<=slot<12:
        return [],[]
    # Anchor phases at 06:00. Midnight belongs to the previous daytime window.
    offset=(slot-12)%48
    hot,cold=[],[]
    for aid,ad in ads.items():
        if not ad.get("act"): continue
        period=period_slots(ad,now,etagi)
        if ad.get('c')==etagi and boosts.get(aid,0)>now:
            period=1
        last=ad.get("m") or 0
        # A newly discovered ad is measured immediately. Repeated empty responses
        # use their normal phase after the discovery slot.
        first=not last and now-(ad.get("fs") or 0)<1800
        due=offset%period==phase(aid,period)
        # Catch up missed slots only within the current daytime window.
        # Last attempt, not last success, avoids hammering unavailable counters.
        previous=attempts.get(aid) or last
        start=now-(offset*1800+local.minute%30*60+local.second)
        missed=False
        if previous>=start and previous<now and not due:
            prev_slot=int((previous-start)//1800)
            missed=any(k%period==phase(aid,period) for k in range(prev_slot+1,offset))
        if first or due or missed:
            (hot if period==1 or first else cold).append(aid)
    return hot,cold

def update_boosts(previous, events, ads, now, etagi, duration_seconds):
    """Explicit duration supplied by caller; no production default."""
    result={aid:until for aid,until in previous.items()
            if until>now and ads.get(aid,{}).get("act")}
    for _,aid,kind,old,new in events:
        ad=ads.get(aid,{})
        if not ad.get("act") or ad.get("c")!=etagi: continue
        if kind in ("price","raise","back") or (kind in ("promo_hl","promo_pp","promo_rb") and new):
            result[aid]=max(result.get(aid,0),now+duration_seconds)
    return result
