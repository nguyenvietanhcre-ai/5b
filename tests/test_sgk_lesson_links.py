import unittest
from unittest.mock import patch
from backend import sgk_lesson_links as links

class SgkLessonLinkTests(unittest.TestCase):
 def setUp(self):
  p=patch.object(links,'supplement_versions',return_value=[]);p.start();self.addCleanup(p.stop)
 def test_pins_and_latest_eligibility_required(self):
  row={'version_id':12,'content_key':'q','pin_sha256':'good'}
  entry={'grade':2,'questions':[{'versionId':12,'contentKey':'q','pinSha256':'good'}]}
  with patch.object(links,'links',return_value={'lesson':entry}),patch.object(links.bank,'rows',return_value=[]),patch.object(links.bank,'info',return_value=row),patch.object(links.bank,'allowed',return_value=True) as allowed:
   self.assertEqual(links.versions(None,2,'lesson'),[12])
   allowed.assert_called_once_with(None,12,purpose='self-study')
   row['pin_sha256']='changed'
   self.assertEqual(links.versions(None,2,'lesson'),[])
   row['pin_sha256']='good';allowed.return_value=False
   self.assertEqual(links.versions(None,2,'lesson'),[])
 def test_lesson_grade_and_original_links(self):
  rows=[{'version_id':3,'metadata_json':'{"lessonKeys":["lesson"]}'},{'version_id':7,'metadata_json':'{"lessonKeys":["other"]}'}]
  with patch.object(links,'links',return_value={'lesson':{'grade':5,'questions':[{'versionId':12}]}}),patch.object(links.bank,'rows',return_value=rows),patch.object(links.bank,'info') as info:
   self.assertEqual(links.versions(None,2,'lesson'),[3]);info.assert_not_called()
 def test_manifest_explicit_grade_and_unique_pins(self):
  for key,entry in links.links().items():
   self.assertTrue(key.startswith('g'+str(entry['grade'])+'-sgk-'))
   self.assertTrue(entry['basis']);self.assertEqual(entry['teacherReview'],'pending')
   ids=[p['versionId'] for p in entry['questions']]
   self.assertEqual(len(ids),len(set(ids)))
   for pin in entry['questions']:self.assertEqual(len(pin['pinSha256']),64)
