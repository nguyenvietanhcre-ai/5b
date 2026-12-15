import concurrent.futures,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import database,platform_api as api,practice_ai as ai,practice_assessment as assessment
import test_platform_api as fixtures

class PracticeAITests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.path=Path(cls.temp.name)/'main.sqlite3';database.initialize(cls.path);api.seed_catalog(cls.path)
  from backend.arena import Arena
  cls.server=SimpleNamespace(database_path=cls.path,arena=Arena(),review_upgrades=True,native_python_backend=True)
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def student(self):
  c,s,*_=fixtures.PlatformTests.user(self)
  with api.connect(self.path,True)as db:
   db.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z'WHERE id=?",(s['account']['id'],))
   sid=db.execute('SELECT id FROM students WHERE account_id=?',(s['account']['id'],)).fetchone()[0]
  return c,sid
 def question(self):return {'id':'essay-source-v1','revision':1,'responseMode':'essay','problem':'Tính 8 + 5 và trình bày cách làm.','answer':'13','steps':['Gộp 8 với 5 được 13.'],'assessment':{'version':assessment.VERSION,'maxPoints':'2'}}
 def add(self,sid,attempt,answer='8 + 5 = 13'):
  with api.connect(self.path,True)as db:
   from backend import entitlement_ledger as ledger
   if not db.execute('SELECT 1 FROM school_exam_attempts WHERE id=?',(attempt,)).fetchone():
    snapshot={'kind':'simulation','practiceWallet':'exam_school','questions':[self.question()]}
    db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at) VALUES(?,?,?,?,?,?,?,?,?)',(attempt,sid,attempt,'synthetic',api.packed(snapshot),'["original"]',api.stamp(),'2099-01-01T00:00:00Z',api.stamp()))
    ledger.grant(db,sid,'exam_school','ai-test:'+attempt,1,'2020-01-01T00:00:00Z');ledger.spend(db,sid,'exam_school','school:'+attempt,1,api.stamp())
   ai.enqueue(db,'school',attempt,sid,[self.question()],[answer]);return dict(ai.jobs(db,'school',attempt)[0])
 def test_score_weight_and_unknown_weights(self):
  self.assertEqual(assessment.earned('2',6),'1.2');self.assertIsNone(assessment.earned(None,6));self.assertIsNone(assessment.earned('2',11));self.assertIsNone(assessment.points('NaN'))
 def test_queue_is_idempotent_and_late_notifications_do_not_change_answers(self):
  c,sid=self.student();row=self.add(sid,'q-idempotent');self.add(sid,'q-idempotent','changed client text')
  with api.connect(self.path)as db:self.assertEqual(len(ai.jobs(db,'school','q-idempotent')),1);self.assertEqual(ai.jobs(db,'school','q-idempotent')[0]['submission_text'],'8 + 5 = 13')
 def test_grade_weighted_once_and_reopen_never_calls_again(self):
  c,sid=self.student();row=self.add(sid,'q-score');calls=[]
  def grade(problem,text):calls.append(text);return {'provider':'openai','score':6,'total':10,'status':'done','criteria':[],'summary':'Thiếu một bước.'}
  with patch.object(ai,'paid',side_effect=lambda database,job,op,content,action:action()):
   state,result,_=ai.process(self.path,row,grade=grade)
  self.assertEqual(state,'done');self.assertEqual(result['earnedPoints'],'1.2');self.assertEqual(len(calls),1)
  with api.connect(self.path,True)as db:
   db.execute("UPDATE practice_ai_jobs SET state='done',result_json=?WHERE id=?",(json.dumps(result),row['id']))
   payload={'questions':[{'correct':None,'assessment':{'maxPoints':'2'}}]};ai.attach(db,'school','q-score',payload)
   self.assertEqual(payload['aiAssessment']['finalScore'],'1.2')
 def test_provider_failure_reports_stage_without_fabricated_zero(self):
  c,sid=self.student();row=self.add(sid,'q-fail')
  with api.connect(self.path,True)as db:db.execute("UPDATE practice_ai_jobs SET state='failed',error_json=?WHERE id=?",(json.dumps(ai.error('api_quota_exhausted')),row['id']))
  with api.connect(self.path)as db:
   payload={'questions':[{'correct':None,'assessment':{'maxPoints':'2'}}]};ai.attach(db,'school','q-fail',payload)
  self.assertIsNone(payload['aiAssessment']['finalScore']);self.assertEqual(payload['aiAssessment']['jobs'][0]['error']['action'],'admin')
 def test_foreign_owner_cannot_confirm_or_retry(self):
  a,sid=self.student();b,other=self.student();row=self.add(sid,'q-foreign')
  with api.connect(self.path,True)as db:
   session=api.read_session(b,db)
   with self.assertRaises(api.APIError)as caught:ai.dispatch(b,db,session,'POST','/api/v1/practice-ai/jobs/'+row['id']+'/retry',{'confirmed':True})
   self.assertEqual(caught.exception.status,404)
 def test_student_error_and_provider_error_have_different_actions(self):
  self.assertEqual(ai.error('input_image')['action'],'student');self.assertEqual(ai.error('provider_error')['action'],'retry');self.assertIn('không cần sửa bài',ai.error('api_quota_exhausted')['message'])
 def test_exact_call_ledger_deduplicates_and_rejects_changed_content(self):
  c,sid=self.student();row=self.add(sid,'q-ledger');count=[]
  result=ai.paid(self.path,row,'grade',b'answer',lambda:count.append(1)or{'score':6})
  self.assertEqual(ai.paid(self.path,row,'grade',b'answer',lambda:count.append(2)),result);self.assertEqual(count,[1])
  with self.assertRaises(ai.JobError):ai.paid(self.path,row,'grade',b'changed',lambda:None)
 @unittest.skipUnless((Path(ai.__file__).parent/'school-exam-data/catalogue-all.json').exists(), 'Private source-paper evidence requires release QA.')
 def test_source_choice_labels_do_not_turn_short_answers_into_essays(self):
  rows=[q for q in assessment.manifest().values()if q['paper']=='amsterdam-2023'and q['originalLabel'].endswith('Câu 11')];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['classification'],'short')
  self.assertEqual(assessment.main_rule({'answerKind':'text'},'typed'),'typed');self.assertEqual(assessment.main_rule({'responseType':'essay'},'typed'),'essay')
 def test_mixed_exam_scores_without_counting_essay_twice(self):
  c,sid=self.student();row=self.add(sid,'q-mixed')
  with api.connect(self.path,True)as db:
   db.execute("UPDATE practice_ai_jobs SET position=2,state='done',result_json=? WHERE id=?",(json.dumps({'score':6}),row['id']))
   result={'questions':[{'correct':True,'assessment':{'maxPoints':'1'}},{'correct':False,'assessment':{'maxPoints':'2'}},{'correct':None,'assessment':{'maxPoints':'2'}}]}
   ai.attach(db,'school','q-mixed',result);self.assertEqual(result['aiAssessment']['finalScore'],'2.2');self.assertEqual(result['aiAssessment']['maximum'],'5')
 def test_parallel_claims_process_one_job_only(self):
  c,sid=self.student();row=self.add(sid,'q-parallel')
  # Isolate this cohort from queued jobs created by other test methods.
  with api.connect(self.path,True)as db:db.execute("UPDATE practice_ai_jobs SET state='done' WHERE id<>?",(row['id'],))
  calls=[]
  def scorer(problem,text):calls.append(text);return {'provider':'openai','status':'done','score':6}
  with patch.object(ai,'paid',side_effect=lambda database,job,op,content,action:action()):
   with concurrent.futures.ThreadPoolExecutor(max_workers=12)as pool:list(pool.map(lambda _:ai.step(self.path,grade=scorer),range(30)))
  self.assertEqual(len(calls),1)
 def test_source_problem_is_not_auto_graded_if_ambiguous(self):
  q=self.question();q['status']='source_issue';self.assertIsNone(assessment.rubric(q))
 def test_network_grading_does_not_hold_learning_writer(self):
  c,sid=self.student();row=self.add(sid,'q-no-writer')
  def scorer(problem,text):
   with api.connect(self.path,True)as other:other.execute('SELECT 1')
   return {'provider':'openai','status':'done','score':6}
  with patch.object(ai,'paid',side_effect=lambda database,job,op,content,action:action()):self.assertEqual(ai.process(self.path,row,grade=scorer)[0],'done')
 def test_repair_keeps_original_submission_and_is_idempotent(self):
  import io,base64
  from PIL import Image
  c,sid=self.student();row=self.add(sid,'q-repair');snapshot=json.dumps({'questions':[self.question()]})
  image=io.BytesIO();Image.new('RGB',(32,32),'white').save(image,format='PNG');body={'image':{'mime':'image/png','data':base64.b64encode(image.getvalue()).decode()},'requestKey':'repair-test-once'}
  with api.connect(self.path,True)as db:
   db.execute("UPDATE practice_ai_jobs SET state='failed',error_json=?WHERE id=?",(json.dumps(ai.error('input_image')),row['id']));session=api.read_session(c,db)
   ai.dispatch(c,db,session,'POST','/api/v1/practice-ai/jobs/'+row['id']+'/repair',body)
   ai.dispatch(c,db,session,'POST','/api/v1/practice-ai/jobs/'+row['id']+'/repair',body)
   self.assertEqual(db.execute('SELECT count(*)FROM school_exam_attachments WHERE attempt_id=?',('q-repair',)).fetchone()[0],0)
   self.assertEqual(db.execute('SELECT count(*)FROM practice_ai_uploads u JOIN practice_ai_jobs j ON j.id=u.job_id WHERE j.attempt_id=?',('q-repair',)).fetchone()[0],1)
   self.assertEqual(db.execute('SELECT answers FROM school_exam_attempts WHERE id=?',('q-repair',)).fetchone()[0],'["original"]')
   new=dict(ai.jobs(db,'school','q-repair')[0]);self.assertEqual(new['generation'],2)
  with patch.object(ai,'paid',side_effect=lambda database,job,op,content,action:action()):
   state,result,transcript=ai.process(self.path,new,grade=lambda *_:None,ocr=lambda *_:{'text':'8 + 5 = 13','uncertain':False})
  self.assertEqual(state,'confirm');self.assertIn('8 + 5 = 13',transcript['text'])
