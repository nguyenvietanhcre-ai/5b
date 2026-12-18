"""Submission drives the provider once; SQLite and cloud use committed phases."""
import json,sqlite3,unittest,secrets,sys
from pathlib import Path
from unittest.mock import patch
from backend import practice_ai as ai,ai_provider as provider,platform_api as api
import test_practice_ai as fixtures

class SubmitFlowTests(unittest.TestCase):
 setUpClass=classmethod(fixtures.PracticeAITests.setUpClass.__func__)
 tearDownClass=classmethod(fixtures.PracticeAITests.tearDownClass.__func__)
 student=fixtures.PracticeAITests.student
 question=fixtures.PracticeAITests.question
 add=fixtures.PracticeAITests.add
 def job(self):
  c,sid=self.student();return c,self.add(sid,'submit-'+secrets.token_hex(12))
 def grade(self,*_):return {'provider':'openai','status':'done','score':6,'total':10,'summary':'Em cần bổ sung một bước.','usage':{'estimatedCost':.002}}
 def test_authenticated_process_returns_score_and_replay_does_not_call(self):
  c,row=self.job();route='/api/v1/practice-ai/jobs/'+row['id']+'/process';calls=[]
  def grade(*args):calls.append(1);return self.grade(*args)
  with patch.object(provider,'ready',return_value=True),patch.object(ai.ai_runtime,'enabled',return_value=True),patch.object(provider,'grade',side_effect=grade):
   for _ in range(2):
    c.path=route;c.headers['X-CSRF-Token']=c.csrf
    payload,status=api.dispatch(c,'POST',route,{})
    payload,status=ai.complete_request(c,'POST',route,payload,status)
    self.assertEqual(payload['job']['state'],'done');self.assertEqual(payload['job']['result']['score'],6)
  self.assertEqual(calls,[1])
 def test_foreign_or_missing_csrf_cannot_start_provider(self):
  c,row=self.job();other,_=self.student();route='practice-ai/jobs/'+row['id']+'/process'
  with patch.object(provider,'grade')as grade:
   with self.assertRaises(api.APIError):other.call(route,{})
   c.csrf='wrong'
   with self.assertRaises(api.APIError):c.call(route,{})
   grade.assert_not_called()
 def test_clear_image_automatically_reaches_grade_but_uncertain_image_waits(self):
  for uncertain in [False,True]:
   c,row=self.job();snapshot=json.loads(row['snapshot_json']);snapshot['files']=['repair:fixture'];row['snapshot_json']=json.dumps(snapshot)
   calls=[]
   with patch.object(ai,'read_image',return_value={'payload':b'synthetic','mime':'image/png'}),patch.object(ai,'paid',side_effect=lambda db,j,op,content,action:action()):
    result=ai.process(self.path,row,grade=lambda *args:calls.append(1)or self.grade(*args),ocr=lambda *_:{'text':'8 + 5 = 13','uncertain':uncertain})
   self.assertEqual(result[0],'confirm'if uncertain else'done');self.assertEqual(len(calls),0 if uncertain else 1)
   self.assertIn('8 + 5 = 13',result[2]['text'])
 def test_unavailable_provider_finishes_with_actionable_error(self):
  _,row=self.job()
  with patch.object(provider,'ready',return_value=False),patch.object(ai.ai_runtime,'enabled',return_value=True):ai.step(self.path,job_id=row['id'])
  with api.connect(self.path)as db:updated=db.execute('SELECT * FROM practice_ai_jobs WHERE id=?',(row['id'],)).fetchone()
  self.assertEqual(updated['state'],'failed');self.assertEqual(json.loads(updated['error_json'])['code'],'unavailable')
 def test_cloud_storage_commits_reservation_before_network_and_deduplicates(self):
  sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'cloudflare'))
  from sqlite_storage import StorageDatabase
  from test_storage import FakeStorage
  _,row=self.job();storage=FakeStorage()
  native=sqlite3.connect(self.path)
  try:native.backup(storage.db)
  finally:native.close()
  cloud=StorageDatabase(storage);cloud.external_journey=True;calls=[]
  def grade(*args):
   self.assertEqual(storage.depth,0)
   self.assertEqual(storage.db.execute("SELECT state FROM ai_calls WHERE attempt_id=?",('practice:'+row['id'],)).fetchone()[0],'running')
   calls.append(1);return self.grade(*args)
  with patch.object(provider,'ready',return_value=True),patch.object(ai.ai_runtime,'enabled',return_value=True),patch.object(provider,'grade',side_effect=grade):
   self.assertTrue(ai.step(cloud,job_id=row['id']));self.assertFalse(ai.step(cloud,job_id=row['id']))
  self.assertEqual(calls,[1]);self.assertEqual(storage.db.execute('SELECT state FROM practice_ai_jobs WHERE id=?',(row['id'],)).fetchone()[0],'done')
  self.assertAlmostEqual(storage.db.execute('SELECT reservation FROM ai_calls WHERE attempt_id=?',('practice:'+row['id'],)).fetchone()[0],.002)
  storage.db.close()
 def test_omitted_steps_are_zero_while_unsupported_positive_marks_wait_for_review(self):
  problem={'prompt':'Tính 8+5','rubric':[{'title':'Trình bày cách làm','points':10}],'thinking':'Đọc đề.','insight':'Cộng.','detail':['8+5=13']}
  def response(status):return {'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps({'summary':'Em chưa trình bày cách làm.','criteria':[{'status':status,'comment':'Cần viết phép cộng.','evidence':[]}]})}]}],'usage':{'input_tokens':10,'output_tokens':10}}
  missing=provider.grade(problem,'13',lambda _:response('incorrect'));self.assertEqual(missing['score'],0)
  unsupported=provider.grade(problem,'13',lambda _:response('correct'));self.assertIsNone(unsupported['score'])

if __name__=='__main__':unittest.main()
