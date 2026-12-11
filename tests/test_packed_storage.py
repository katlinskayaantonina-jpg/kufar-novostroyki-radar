import unittest
import sys
import gzip
import json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"collector"))
import packed_storage as p

class Memory:
    def __init__(self):self.data={};self.writes=0
    def _get_bytes(self,k):return self.data.get(k)
    def put_bytes(self,k,v):self.data[k]=v;self.writes+=1

class PackedTests(unittest.TestCase):
    def setUp(self):
        self.kv=Memory()
        self.value={"ads":{str(i):{"t":"Квартира 🏡","p":i,"u":str(i)*20} for i in range(500)},"last_run":123,"generated":123,"updated":123}
    def test_roundtrip(self):
        for name in p.NAMES:
            m=p.stage(self.kv,name,self.value)
            self.assertEqual(len(m["packs"]),1)
            self.assertEqual(sum(len(x["parts"]) for x in m["packs"]),16)
            p.publish(self.kv,name,m,None)
            raw=gzip.decompress(p.read_bytes(self.kv,name))
            self.assertEqual(raw,json.dumps(self.value,ensure_ascii=False,separators=(",",":")).encode())
        self.assertEqual(self.kv.writes,6)
    def test_prior_preserved(self):
        m=p.stage(self.kv,"state",self.value)
        p.publish(self.kv,"state",m,None)
        v={**self.value,"last_run":124}
        n=p.stage(self.kv,"state",v,m)
        self.assertEqual(json.loads(gzip.decompress(p.read_bytes(self.kv,"state",m))),self.value)
        p.publish(self.kv,"state",n,m)
        self.assertEqual(json.loads(gzip.decompress(p.read_bytes(self.kv,"state"))),v)
    def test_corruption(self):
        m=p.stage(self.kv,"fast",self.value)
        self.kv.data[m["packs"][0]["key"]]=b"broken"
        with self.assertRaises(RuntimeError):p.read_bytes(self.kv,"fast",m)
    def test_missing_manifest(self):
        with self.assertRaises(RuntimeError):p.read_bytes(self.kv,"catalog")
    def test_missing_part(self):
        m=p.stage(self.kv,"catalog",self.value)
        m["packs"][0]["parts"].pop()
        with self.assertRaises(RuntimeError):p.read_bytes(self.kv,"catalog",m)
    def test_no_history_loss(self):
        m=p.stage(self.kv,"state",self.value)
        with self.assertRaises(RuntimeError):p.stage(self.kv,"state",{**self.value,"ads":{}},m)
    def test_multiple_packs(self):
        raw,groups=p.build(self.value)
        n=sum(len(x) for x in groups[0])
        raw,groups=p.build(self.value,limit=(n+1)//2)
        self.assertGreater(len(groups),1)
        self.assertEqual(gzip.decompress(b"".join(x for g in groups for x in g)),raw)
    def test_unchanged(self):
        m=p.stage(self.kv,"state",self.value)
        p.publish(self.kv,"state",m,None)
        w=self.kv.writes
        p.write(self.kv,"state",self.value)
        self.assertEqual(w,self.kv.writes)

    def test_collector_native_json_types(self):
        value={**self.value,"polygon":[(27.5,53.9),(27.6,53.8)],"numeric_keys":{123:"x"}}
        m=p.stage(self.kv,"state",value)
        p.publish(self.kv,"state",m,None)
        raw=gzip.decompress(p.read_bytes(self.kv,"state"))
        self.assertEqual(raw,json.dumps(value,ensure_ascii=False,separators=(",",":")).encode())
        self.assertEqual(json.loads(raw)["polygon"],[[27.5,53.9],[27.6,53.8]])
