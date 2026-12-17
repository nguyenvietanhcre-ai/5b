import unittest
import test_cdnc_response_variants as fixtures
from backend import cdnc_bank,cdnc_variants
from backend.question_source_batch import SourceBatch


class SourceVariantBatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ResponseVariantTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.db=self.f.db
        self.children=[]
        for n in range(10):
            spec=self.f.spec();spec['id']='fill-v'+str(n)
            self.children.append(cdnc_variants.append(self.db,self.f.core,spec))
    def test_parent_pins_are_loaded_once_and_payloads_match_for_one_or_ten_variants(self):
        expected={vid:cdnc_bank.info(self.db,vid)for vid in self.children};counts=[]
        for selected in(self.children[:1],self.children):
            sql=[];self.db.set_trace_callback(sql.append)
            source=SourceBatch(self.db,selected)
            result={vid:cdnc_bank.info(source,vid)for vid in selected}
            self.db.set_trace_callback(None)
            self.assertEqual(result,{vid:expected[vid]for vid in selected})
            self.assertIn(self.f.core,source.ids);counts.append(len(sql))
        self.assertEqual(counts[0],counts[1])
