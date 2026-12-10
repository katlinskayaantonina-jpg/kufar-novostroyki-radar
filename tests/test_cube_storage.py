import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"collector"))
import cube_storage as cs

class FakeKV:
    def __init__(self):
        self.data={"status":cs.encode({"last_run":1,"quality":"full"})}
        self.writes=[]
    def _get_bytes(self,key):return self.data.get(key)
    def put_bytes(self,key,data):
        self.data[key]=data
        self.writes.append(key)
    def put_json(self,key,value):
        self.put_bytes(key,cs.encode(value))
        return len(self.data[key])

class MonthlyPrimaryTests(unittest.TestCase):
    def setUp(self):
        self.k=FakeKV()
        self.c={"meta":{"x":1},"days":{"2026-10-31":{"runs":[1],"ev":[[1,"a","new"]]},"2026-11-01":{"runs":[2],"a":{"a":[4,2]}}}}
    def activate(self):
        m=cs.stage(self.k,self.c,1,{})
        cs.commit(self.k,m,{})
        return m
    def test_exact_restore_and_no_legacy_write(self):
        old=self.activate()
        self.assertEqual(cs.read(self.k,old),self.c)
        self.k.writes.clear()
        later={"meta":{"x":1},"days":{**self.c["days"],"2026-11-02":{"runs":[3]}}}
        cs.write(self.k,later,2)
        self.k.data["status"]=cs.encode({"last_run":2,"quality":"full"})
        new=cs.manifest(self.k)
        self.assertEqual(cs.read(self.k,new),later)
        self.assertEqual(old["months"]["2026-10"],new["months"]["2026-10"])
        self.assertNotEqual(old["months"]["2026-11"]["key"],new["months"]["2026-11"]["key"])
        self.assertNotIn("cube",self.k.writes)
        self.assertEqual(cs.read(self.k,old,False),self.c)
    def test_failed_stage_preserves_old_revision(self):
        old=self.activate()
        later={"days":{**self.c["days"],"2026-12-01":{"runs":[3]}}}
        with patch.object(cs,"verify",side_effect=RuntimeError("failed")):
            with self.assertRaises(RuntimeError):cs.stage(self.k,later,2,old)
        self.assertEqual(cs.manifest(self.k),old)
        self.assertEqual(cs.read(self.k,old),self.c)
    def test_missing_month_is_error_not_old_legacy(self):
        old=self.activate()
        del self.k.data[old["months"]["2026-10"]["key"]]
        with self.assertRaises(RuntimeError):cs.read(self.k,old)
    def test_reject_day_loss(self):
        old=self.activate()
        with self.assertRaises(RuntimeError):cs.stage(self.k,{"days":{"2026-11-01":{}}},2,old)
    def test_legacy_before_activation(self):
        cs.write(self.k,self.c,1)
        self.assertEqual(cs.decode(self.k.data["cube"]),self.c)

    def test_journal_recovery_after_durable_state_write(self):
        old=self.activate()
        later={"meta":{"x":1},"days":{**self.c["days"],"2026-11-02":{"runs":[3]}}}
        staged=cs.prepare(self.k,later,2,old)
        self.assertEqual(cs.manifest(self.k),old)
        self.assertEqual(cs.load_for_collection(self.k,{"last_run":1}),self.c)
        self.assertEqual(cs.load_for_collection(self.k,{"last_run":2}),later)
        self.assertEqual(cs.manifest(self.k),staged)
        with self.assertRaises(RuntimeError):cs.load_for_collection(self.k,{"last_run":3})
    def test_derivative_cannot_overwrite_authoritative_manifest(self):
        old=self.activate()
        self.k.put_bytes(cs.LEGACY_MANIFEST,cs.encode({"v":1,"dates":[]}))
        self.assertEqual(cs.manifest(self.k),old)
    def test_no_downgrade_if_primary_missing_after_cutover(self):
        self.activate()
        self.k.data["status"]=cs.encode({"last_run":2,"cube_storage":"monthly-primary-v1"})
        del self.k.data[cs.MANIFEST]
        with self.assertRaises(RuntimeError):cs.manifest(self.k)
