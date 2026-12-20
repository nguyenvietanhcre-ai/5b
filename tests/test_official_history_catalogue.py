"""All private official papers must remain readable after the AI field overlay."""
import copy,json,unittest
from unittest.mock import patch
from backend import school_catalogue as catalogue,practice_assessment as assessment,platform_api as api

PRIVATE_READY=all((catalogue.D/name).is_file()for name in ('catalogue-all.json','learning-policy.json','assessment-v1.json'))

@unittest.skipUnless(PRIVATE_READY,'Full official catalogue requires the private release dataset.')
class OfficialHistoryCatalogueTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.sources=[p for p in json.loads((catalogue.D/'catalogue-all.json').read_text(encoding='utf8'))if p['kind']=='official'];cls.papers=[]
  for source in cls.sources:
   if catalogue.source_completeness(source)['exportableSource']:paper=catalogue.learning_paper(source)
   else:
    # Historical snapshots can predate a withdrawal. Build only the test
    # snapshot here; restore the actual source guard before any assertions.
    with patch.object(catalogue,'source_completeness',return_value={'exportableSource':True}):paper=catalogue.learning_paper(source)
   cls.papers.append(paper)

 def test_legacy_scalar_and_original_json_survive_ai_overlay_for_entire_catalogue(self):
  for paper in self.papers:
   pristine=copy.deepcopy(paper)
   for original,current in zip(paper['questions'],assessment.school_paper(paper)['questions']):
    with self.subTest(paper=paper['id'],question=original['id']):
     fields=original['answerFields'];values={f['id']:('0'if f['kind']!='explanation'else'Nội dung kiểm thử.')for f in fields};expected={**{f['id']:''for f in current['answerFields']if f['kind']=='explanation'},**values}
     self.assertEqual(catalogue.response_values(current,api.packed(values)),expected)
     if len(fields)==1 and fields[0]['kind']!='explanation':
      for scalar in ('0','13','2/7','13,5','x',' 13 '):
       wanted={**{f['id']:''for f in current['answerFields']if f['kind']=='explanation'},fields[0]['id']:scalar};self.assertEqual(catalogue.response_values(current,scalar),wanted)
   self.assertEqual(paper,pristine)

 def test_blank_free_and_paid_fields_and_strict_keys_for_entire_catalogue(self):
  for paper in self.papers:
   paid=assessment.school_paper(paper);free=assessment.free_school_paper(paid)
   for current,restored in zip(paid['questions'],free['questions']):
    with self.subTest(paper=paper['id'],question=current['id']):
     self.assertEqual(catalogue.response_values(current,''),{f['id']:''for f in current['answerFields']})
     values={f['id']:('0'if f['kind']!='explanation'else'Nội dung kiểm thử.')for f in current['answerFields']}
     self.assertEqual(catalogue.response_values(restored,api.packed(values)),{f['id']:values.get(f['id'],'')for f in restored['answerFields']})
     with self.assertRaises(api.APIError):catalogue.response_values(current,api.packed({**values,'unexpected_qa_field':'x'}))

 def test_missing_source_export_guards_remain_enabled(self):
  self.assertTrue(self.sources)
  for source in self.sources:
   if not catalogue.source_completeness(source)['exportableSource']:
    with self.subTest(paper=source['id']):
     with self.assertRaises(api.APIError)as caught:catalogue.learning_paper(source)
     self.assertEqual(caught.exception.status,409)

if __name__=='__main__':unittest.main()
