from radar import KV,bucket_for,day_key,empty_day
from datetime import date,timedelta
from collections import defaultdict,Counter
import bisect,itertools
kv=KV()
cube=kv.get_json("cube"); days=cube["days"]; cat=kv.get_json("catalog")["ads"]
observed=sorted((a["fs"],int(i)) for i,a in cat.items() if i.isdigit() and a.get("fs"))
times=[x[0] for x in observed]; maxima=list(itertools.accumulate((x[1] for x in observed),max))
fast=kv.get_json("fast")["ads"]
groups=defaultdict(list)
for d,D in sorted(days.items()):
    for e in D["ev"]:
        if e[2]!="new" or len(e)<5 or not isinstance(e[4],int):continue
        obs,aid,_,_,placed=e[:5]
        a=cat.get(aid,{})
        idx=bisect.bisect_left(times,a.get("fs") or 0)
        if not idx or a.get("lt0")!=placed or int(aid)<=maxima[idx-1]:continue
        fs=a["fs"]
        points=fast.get(aid,{}).get("points") or []
        delayed=points and points[0][0]-fs>=15*60
        if placed<=fs and day_key(placed) in days and fs-placed<86400 and (delayed or fs-placed>=3*3600 or d!=day_key(placed)):
            groups[day_key(fs)].append((d,e,fs))
changed=0; restored=Counter(); uncertain=0; backed=False
for day,items in sorted(groups.items()):
    ids={e[1] for _,e,_ in items}
    rows=defaultdict(list)
    for offset in (-1,0,1):
        key=(date.fromisoformat(day)+timedelta(days=offset)).isoformat()
        for row in kv.get_json("raw:"+key,default=[]) or []:
            if str(row[0]) in ids:rows[str(row[0])].append(row)
    for old,e,fs in items:
        aid=e[1]; placed=e[4]; dest=day_key(placed)
        if old!=dest:
            days[old]["ev"].remove(e);e=[placed,*e[1:]];days[dest]["ev"].append(e);changed+=1
        samples=sorted(rows[aid],key=lambda r:r[1])
        if not samples or samples[0][1]<fs:continue
        _,t,v,p=samples[0]; target,h=bucket_for(placed,t)
        if target not in days or day_key(t)!=day:continue
        if any(r[2] is None or r[3] is None for r in samples):continue
        expected=[0,0]
        for x,y in zip(samples,samples[1:]):
            if bucket_for(x[1],y[1])[0]==target:
                expected[0]+=max(0,y[2]-x[2]);expected[1]+=max(0,y[3]-x[3])
        D=days[target]; cur=D["a"].get(aid,[0,0]); combined=[expected[0]+v,expected[1]+p]
        if cur==combined:continue
        if cur!=expected or (not v and not p):uncertain+=1;continue
        D["a"][aid]=combined
        D["cov"][str(h)]=D["cov"].get(str(h),0)+1
        a=cat[aid]
        for field,key,n in (("ph",[aid,h],p),("vh",[a.get("pid") or "",a.get("r") or "",h],v)):
            if n:
                entry=next((x for x in D[field] if x[:-1]==key),None)
                if entry:entry[-1]+=n
                else:D[field].append([*key,n])
        e[5:]=[[t,v,p]]
        restored.update(ads=1,views=v,phones=p)
if changed or restored:
    kv.put_json("cube",cube)
print("Historical reconciliation",changed,dict(restored),"unresolved comparisons",uncertain,"candidates",sum(map(len,groups.values())))
