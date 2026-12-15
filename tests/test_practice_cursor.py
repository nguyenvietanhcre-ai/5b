import unittest,secrets
from unittest.mock import patch
import test_practice_unlocks_v2 as fixture
from backend import platform_api as api,practice_exports

class PracticePersistenceTests(unittest.TestCase):
 def setUp(self):
  fixture.PracticeUnlockTests.setUp(self)
  with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 3")]
  with patch.object(practice_exports,'pool',return_value=ids):self.exam=self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':secrets.token_hex(10)})['exam']
 def test_cursor_survives_reload_without_answer_and_rejects_invalid_positions(self):
  key=self.exam['id'];self.client.call('exams/'+key+'/cursor',{'position':2})
  self.assertEqual(self.client.call('exams/'+key)['exam']['index'],2)
  for value in [-1,3,True,'1']:
   with self.assertRaises(api.APIError):self.client.call('exams/'+key+'/cursor',{'position':value})
 def test_paused_deadline_does_not_submit_and_history_keeps_submitted_attempt(self):
  key=self.exam['id']
  with api.connect(self.path,True) as db:db.execute("UPDATE exam_attempts SET started_at='1999-12-31T23:30:00Z',due_at='2000-01-01T00:00:00Z' WHERE exam_id=?",(key,))
  shown=self.client.call('exams/'+key)['exam'];self.assertEqual(shown['runState'],'paused');self.assertNotIn('submittedAt',shown)
  self.client.call('exams/'+key+'/submit',{})
  self.assertTrue(self.client.call('session?view=practice')['state']['exams'][key]['submittedAt'])
  with self.assertRaises(api.APIError):self.client.call('exams/'+key+'/cursor',{'position':1})

 def test_late_answer_does_not_drag_explicit_cursor_backwards(self):
  key=self.exam['id'];self.client.call('exams/'+key+'/cursor',{'position':2})
  answer=self.exam['questions'][0]['options'][0]
  self.client.call('exams/'+key+'/answers',{'position':1,'answer':answer,'revision':self.exam.get('revision',0)})
  shown=self.client.call('exams/'+key)['exam']
  self.assertEqual(shown['index'],2)
  self.assertEqual(shown['answers'][shown['questions'][0]['id']],answer)

if __name__=='__main__':unittest.main()
