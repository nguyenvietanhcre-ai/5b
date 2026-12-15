import json,unittest
from decimal import Decimal
from backend import practice_assessment as a
from backend.school_catalogue import D

@unittest.skipUnless((D/'catalogue-all.json').exists(), 'Private source papers require release QA.')
class SourceAssessmentEvidenceTests(unittest.TestCase):
 def test_original_whole_question_weights_and_split_questions_are_not_conflated(self):
  packs=json.loads((D/'catalogue-all.json').read_text(encoding='utf-8'));papers={p['id']:p for p in packs}
  for key in ('ntt-2018','ntt-2025'):
   q=papers[key]['questions'];weights=[a.metadata(x)['maxPoints']for x in q]
   self.assertTrue(all(weights));self.assertEqual(sum(Decimal(w)for w in weights),Decimal(10))
  cg=papers['cau-giay-2020']['questions']
  self.assertEqual(a.metadata(cg[0])['maxPoints'],'0.75')
  self.assertIsNone(a.metadata(cg[8])['maxPoints']);self.assertIsNone(a.metadata(cg[9])['maxPoints'])
  ntt=papers['ntt-2018']['questions'][10]
  self.assertEqual(a.earned(a.metadata(ntt)['maxPoints'],6),'1.2')

 def test_original_essay_sections_are_preserved_while_short_sections_stay_short(self):
  packs=json.loads((D/'catalogue-all.json').read_text(encoding='utf-8'));papers={p['id']:a.school_paper(p)for p in packs}
  for key,position in [('ngoai-ngu-2019',6),('nam-tu-liem-2020',10),('thanh-xuan-2020',3),('chu-van-an-2025',9),('ngoi-sao-2021',10)]:
   self.assertTrue(papers[key]['questions'][position]['requiresExplanation'],key)
   self.assertEqual(papers[key]['questions'][position]['responseMode'],'essay',key)
   self.assertNotEqual(papers[key]['questions'][0]['responseMode'],'essay',key)
  self.assertTrue(all(q['responseMode']=='essay'for q in papers['ntt-2006']['questions']))
  self.assertNotEqual(papers['amsterdam-2023']['questions'][10]['responseMode'],'essay')
