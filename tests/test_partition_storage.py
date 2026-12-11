import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"collector"))
import partition_storage as ps

class MemoryKV:
    def __init__(self):self.data={}
    def _get_bytes(self,key):return self.data.get(key)
    def put_bytes(self,key,value):self.data[key]=value

class PartitionTests(unittest.TestCase):
    def setUp(self):
        self.kv=MemoryKV()
        self.value={"ads":{str(i):{"price":i,"title":"Квартира"} for i in range(1000)},"last_run":123,"profiles":{"a":{"name":"A"}}}
    def test_roundtrip_all_three(self):
        for name in ps.NAMES:
            m=ps.stage(self.kv,name,self.value)
            self.assertEqual(len(m["parts"]),16)
            r=ps.rebuild(m,self.kv._get_bytes)
            self.assertEqual(r,self.value)
            self.assertEqual(list(r["ads"]),list(self.value["ads"]))
    def test_previous_revision_preserved(self):
        m=ps.stage(self.kv,"state",self.value)
        v={**self.value,"ads":{**self.value["ads"],"0":{"price":999}}}
        n=ps.stage(self.kv,"state",v,m)
        self.assertEqual(ps.rebuild(m,self.kv._get_bytes),self.value)
        self.assertEqual(ps.rebuild(n,self.kv._get_bytes),v)
    def test_corruption(self):
        m=ps.stage(self.kv,"fast",self.value)
        self.kv.data[m["parts"]["a"]["key"]]=b"broken"
        with self.assertRaises(RuntimeError):ps.rebuild(m,self.kv._get_bytes)
    def test_no_identity_loss(self):
        m=ps.stage(self.kv,"catalog",self.value)
        v={**self.value,"ads":{}}
        with self.assertRaises(RuntimeError):ps.stage(self.kv,"catalog",v,m)
    def test_missing_part(self):
        m=ps.stage(self.kv,"state",self.value)
        del self.kv.data[m["parts"]["0"]["key"]]
        with self.assertRaises(RuntimeError):ps.rebuild(m,self.kv._get_bytes)
    def test_empty(self):
        v={"ads":{},"v":1}
        m=ps.stage(self.kv,"fast",v)
        self.assertEqual(ps.rebuild(m,self.kv._get_bytes),v)
