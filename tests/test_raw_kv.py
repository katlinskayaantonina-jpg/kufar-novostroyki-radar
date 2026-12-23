import sys, pathlib, unittest, os, gzip, json
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"collector"))
from kv import KV
class MemoryKV(KV):
    def __init__(self): self.data={}
    def _get_bytes(self,key): return self.data.get(key)
    def put_bytes(self,key,data,ttl_seconds=None): self.data[key]=data
class RawKVTests(unittest.TestCase):
    def test_mixed_append_rollback(self):
        kv=MemoryKV()
        rows=[["a",1,0,0],["a",2,0,0],["b",2,5,1]]
        with patch.dict(os.environ,{"RADAR_RAW_COMPACT":"0"}):
            kv.put_json("raw:old",rows)
        with patch.dict(os.environ,{"RADAR_RAW_COMPACT":"1"}):
            kv.put_json("raw:new",rows)
            self.assertIsInstance(json.loads(gzip.decompress(kv.data["raw:new"])),dict)
            self.assertEqual(kv.get_json("raw:old"),rows)
            self.assertEqual(kv.get_json("raw:new"),rows)
            more=rows+[["a",3,2,1]]
            kv.put_json("raw:new",kv.get_json("raw:new")+more[-1:])
        with patch.dict(os.environ,{"RADAR_RAW_COMPACT":"0"}):
            self.assertEqual(kv.get_json("raw:new"),more)
            kv.put_json("raw:new",more)
            self.assertEqual(json.loads(gzip.decompress(kv.data["raw:new"])),more)
    def test_other_keys_unchanged(self):
        kv=MemoryKV()
        with patch.dict(os.environ,{"RADAR_RAW_COMPACT":"1"}):
            kv.put_json("other",{"x":1})
        self.assertEqual(kv.get_json("other"),{"x":1})
        self.assertEqual(kv.get_json("raw:missing",[]),[])
    def test_corrupt_rejected(self):
        kv=MemoryKV()
        kv.data["raw:bad"]=gzip.compress(b'{"format":"unknown"}')
        with self.assertRaises(ValueError): kv.get_json("raw:bad")
