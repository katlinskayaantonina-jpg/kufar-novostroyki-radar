import sys, pathlib, unittest, json, random
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"collector"))
from raw_codec import pack, unpack
class RawCodecTests(unittest.TestCase):
    def test_empty(self): self.assertEqual(unpack(pack([])), [])
    def test_legacy(self): self.assertEqual(unpack([["a",1,0,0]]), [["a",1,0,0]])
    def test_interleaved(self):
        rows=[["a",1,0,0],["b",2,3,4],["a",3,0,0],["a",3,0,0],["b",4,0,0],["a",5,None,0]]
        self.assertEqual(unpack(json.loads(json.dumps(pack(rows)))),rows)
    def test_random(self):
        rng=random.Random(42)
        rows=[[str(rng.randrange(100)),i,rng.randrange(4),rng.randrange(2)] for i in range(20000)]
        self.assertEqual(unpack(pack(rows)),rows)
    def test_duplicate(self):
        obj=pack([["a",1,0,0],["b",2,0,0]])
        obj["groups"]["b"][0][0]=0
        with self.assertRaises(ValueError): unpack(obj)
    def test_missing_baseline(self):
        obj=pack([["a",1,0,0]])
        obj["groups"]["a"][0]=[0,1]
        with self.assertRaises(ValueError): unpack(obj)
    def test_unknown(self):
        with self.assertRaises(ValueError): unpack({"format":"unknown"})
    def test_missing(self):
        obj=pack([["a",1,0,0]])
        obj["count"]=2
        with self.assertRaises(ValueError): unpack(obj)
if __name__=="__main__": unittest.main()
