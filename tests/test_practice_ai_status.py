"""Real authorization and SQLite metadata polling; provider always synthetic."""
import json,secrets,unittest
from unittest.mock import patch
from backend import practice_ai as ai,practice_ai_status as status,platform_api as api
import test_practice_ai as fixtures

class PracticeAIStatusTests(unittest.TestCase):
 setUpClass=classmethod(fixtures.PracticeAITests.setUpClass.__func__)
 tearDownClass=classmethod(fixtures.PracticeAITests.tearDownClass.__func__)
 student=fixtures.PracticeAITests.student
 question=fixtures.PracticeAITests.question
 add=fixtures.PracticeAITests.add
 def create(self):
  c,sid=self.student();attempt=secrets.token_hex(16);row=self.add(sid,attempt);return c,sid,attempt,row
 def route(self,row):return 'practice-ai/jobs/'+row['id']+'/status'
 def test_owned_status_is_read_only_bounded_and_has_no_private_payload(self):
  c,sid,attempt,row=self.create();traces=[]
  with api.connect(self.path)as db:
   session=api.read_session(c,db);db.set_trace_callback(traces.append)
   before=db.total_changes
   with patch.object(ai,'process',side_effect=AssertionError('Status must never process AI')):
    result=ai.dispatch(c,db,session,'GET','/api/v1/'+self.route(row),None)
   self.assertEqual(db.total_changes,before)
  self.assertEqual(set(result),{'version','pending','queuedJobId'});self.assertTrue(result['pending']);self.assertEqual(result['queuedJobId'],row['id'])
  self.assertEqual(len(result['version']),64)
  sql='\n'.join(traces).lower();self.assertNotIn('snapshot_json',sql);self.assertNotIn('submission_text',sql);self.assertNotIn('result_json',sql)
  self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','CREATE'))for s in traces))
  self.assertEqual(c.call(self.route(row)),result)
 def test_foreign_missing_free_and_wrong_method_are_rejected(self):
  c,sid,attempt,row=self.create();other,_=self.student()
  for who,route,body in [(other,self.route(row),None),(c,'practice-ai/jobs/'+'0'*32+'/status',None),(c,self.route(row),{})]:
   with self.assertRaises(api.APIError):who.call(route,body)
  with api.connect(self.path,True)as db:db.execute("UPDATE accounts SET vip_expires_at=NULL WHERE id=(SELECT account_id FROM students WHERE id=?)",(sid,))
  with self.assertRaises(api.APIError)as caught:c.call(self.route(row))
  self.assertIn(caught.exception.status,(403,404))
 def test_each_transition_and_latest_retry_change_version_without_old_result_payload(self):
  c,sid,attempt,row=self.create();seen=[c.call(self.route(row))['version']]
  for state in('running','confirm','queued','needs_review','failed','done'):
   with api.connect(self.path,True)as db:db.execute('UPDATE practice_ai_jobs SET state=?,result_json=?,error_json=? WHERE id=?',(state,'{"score":6,"private":"sentinel"}','{"private":"error"}',row['id']))
   result=c.call(self.route(row));self.assertNotEqual(result['version'],seen[-1]);seen.append(result['version']);self.assertNotIn('sentinel',json.dumps(result))
  with api.connect(self.path,True)as db:
   new=secrets.token_hex(16);db.execute("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at,generation)SELECT ?,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,'queued',created_at,updated_at,generation+1 FROM practice_ai_jobs WHERE id=?",(new,row['id']))
  result=c.call(self.route(row));self.assertNotEqual(result['version'],seen[-1]);self.assertEqual(result['queuedJobId'],new)
 def test_initial_report_token_uses_exact_rows_already_rendered(self):
  c,sid,attempt,row=self.create()
  with api.connect(self.path)as db:
   result={'questions':[{'correct':None,'assessment':{'maxPoints':'2'}}]};ai.attach(db,'school',attempt,result)
  token=result['aiAssessment']['statusVersion'];self.assertEqual(c.call(result['aiAssessment']['statusPath'])['version'],token)
  # Completion between initial render and the first status request cannot be
  # mistaken for an unchanged result, even when timestamps share a second.
  with api.connect(self.path,True)as db:db.execute("UPDATE practice_ai_jobs SET state='done',result_json='{"+'"score":6'+"}' WHERE id=?",(row['id'],))
  self.assertNotEqual(c.call(self.route(row))['version'],token)
 def test_empty_question_summary_also_has_the_same_version(self):
  c,sid,attempt,row=self.create()
  with api.connect(self.path)as db:
   result={};ai.attach(db,'school',attempt,result)
  self.assertEqual(result['aiAssessment']['statusVersion'],c.call(self.route(row))['version'])
 def test_status_projects_only_latest_attempt_jobs_among_five_thousand_other_jobs(self):
  c,sid,attempt,row=self.create()
  with api.connect(self.path,True)as db:
   db.executemany("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at)VALUES(?,'school',?, ?,0,'synthetic','{}','private payload','queued',?,?)",[(secrets.token_hex(16),'unrelated-'+str(i),sid,api.stamp(),api.stamp())for i in range(5000)])
   plans=db.execute('EXPLAIN QUERY PLAN SELECT id,position,state,generation,updated_at FROM practice_ai_jobs WHERE student_id=? AND provider=? AND attempt_id=? ORDER BY position',(sid,'school',attempt)).fetchall()
   self.assertIn('practice_ai_owner',' '.join(str(tuple(r))for r in plans))
   before=db.total_changes
   for _ in range(30):self.assertEqual(status.read(db,'school',attempt,sid)['queuedJobId'],row['id'])
   self.assertEqual(db.total_changes,before)
 def test_point_process_preserves_single_provider_claim_and_other_queue(self):
  c,sid,attempt,row=self.create();calls=[]
  def scorer(*_):calls.append(1);return{'provider':'openai','status':'done','score':6,'total':10}
  with patch.object(ai,'paid',side_effect=lambda db,j,op,content,action:action()):
   self.assertTrue(ai.step(self.path,job_id=row['id'],grade=scorer));self.assertFalse(ai.step(self.path,job_id=row['id'],grade=scorer))
  self.assertEqual(calls,[1]);self.assertFalse(c.call(self.route(row))['pending'])
  with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT answers FROM school_exam_attempts WHERE id=?',(attempt,)).fetchone()[0],'["original"]')

if __name__=='__main__':unittest.main()
