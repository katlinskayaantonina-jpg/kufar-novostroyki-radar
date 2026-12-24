import sys,pathlib,unittest
from datetime import datetime
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"collector"))
from age_schedule import MINSK,period_slots,select,phase
def ts(h,m=0):
    return int(datetime(2026,12,24,h,m,tzinfo=MINSK).timestamp())
class AgeScheduleTests(unittest.TestCase):
    def test_boundaries(self):
        now=ts(12)
        for age,p in [(0,1),(7,1),(7.01,2),(14,2),(14.01,3),(30,3),(30.01,4),(90,4),(90.01,8)]:
            self.assertEqual(period_slots({"c":"E","lt0":now-age*86400},now,"E"),p)
        self.assertEqual(period_slots({"c":"B"},now,"E"),16)
    def test_night(self):
        ads={"1":{"act":1,"c":"E","fs":ts(1)}}
        for h in range(1,6):
            for m in (0,30): self.assertEqual(select(ads,ts(h,m),"E"),([],[]))
    def test_phases(self):
        now=ts(6)
        for age,p in [(3,1),(10,2),(20,3),(60,4),(100,8)]:
            ads={str(i):{"act":1,"c":"E","lt0":now-age*86400,"m":now-86400} for i in range(1000)}
            seen=[]
            for k in range(p):
                h,c=select(ads,now+k*1800,"E")
                seen.extend(h+c)
            self.assertEqual(len(seen),1000)
            self.assertEqual(len(set(seen)),1000)
    def test_discovery(self):
        now=ts(6)
        aid=next(str(i) for i in range(100) if phase(str(i),16)!=0)
        self.assertEqual(select({aid:{"act":1,"c":"B","fs":now}},now,"E"),([aid],[]))
    def test_inactive(self):
        self.assertEqual(select({"1":{"act":0,"c":"E"}},ts(6),"E"),([],[]))
    def test_missed_slot(self):
        now=ts(9)
        aid=next(str(i) for i in range(100) if phase(str(i),4)==0)
        ads={aid:{"act":1,"c":"E","lt0":now-60*86400,"m":ts(6)}}
        self.assertEqual(select(ads,ts(8,30),"E"),([],[aid]))
        self.assertEqual(select(ads,ts(8,30),"E",{aid:ts(8)}),([],[]))
    def test_morning_no_catchup_stampede(self):
        now=ts(6)
        aid=next(str(i) for i in range(100) if phase(str(i),8)!=0)
        ads={aid:{"act":1,"c":"E","lt0":now-100*86400,"m":now-8*3600}}
        self.assertEqual(select(ads,now,"E"),([],[]))
    def test_boost_events(self):
        from age_schedule import update_boosts
        now=ts(6)
        ads={str(i):{"act":1,"c":"E" if i!=5 else "B","lt0":now-100*86400,"m":now-86400} for i in range(7)}
        events=[[now,str(i),kind,1,new] for i,(kind,new) in enumerate([("price",2),("raise",2),("back",""),("promo_pp",1),("promo_pp",0),("price",2),("photo",1)])]
        boosts=update_boosts({},events,ads,now,"E",7200)
        self.assertEqual(set(boosts),{"0","1","2","3"})
        self.assertTrue(set(boosts).issubset(select(ads,now,"E",boosts=boosts)[0]))
        self.assertEqual(update_boosts(boosts,[],ads,now+7200,"E",7200),{})
        self.assertEqual(select(ads,ts(1),"E",boosts=boosts),([],[]))
