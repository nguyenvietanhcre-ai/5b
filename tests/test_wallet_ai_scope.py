import json,secrets,unittest,sqlite3
from unittest.mock import patch
import test_practice_ai as f
from backend import platform_api as api,practice_ai as ai,practice_assessment as a,school_catalogue as schools,entitlement_ledger as ledger

@unittest.skipUnless((schools.D/'catalogue-all.json').exists(), 'Private school papers require release QA.')
class WalletAIScopeTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  f.PracticeAITests.setUpClass.__func__(cls)
  with api.connect(cls.path,True)as db:schools.initialize(db)
 tearDownClass=classmethod(f.PracticeAITests.tearDownClass.__func__)
 student=f.PracticeAITests.student
 question=f.PracticeAITests.question

 def pay(self,db,sid,exam):
  key='scope-'+secrets.token_hex(12)
  db.execute('UPDATE exam_attempts SET request_key=?WHERE exam_id=?AND student_id=?',('member:'+key,exam,sid))
  ledger.grant(db,sid,'exam_general',key,1,'2020-01-01T00:00:00Z');ledger.spend(db,sid,'exam_general','export:'+key,1,api.stamp())
  db.execute('INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at)VALUES(?,?,?,?,?,?,?)',(sid,key,'scope-test','exam_general',1,api.packed({'examId':exam,'count':3}),api.stamp()))

 def test_free_official_restores_original_policy_and_never_queues(self):
  c,sid=self.student()
  with api.connect(self.path,True)as db:db.execute('UPDATE accounts SET vip_expires_at=NULL WHERE id=(SELECT account_id FROM students WHERE id=?)',(sid,))
  r=c.call('school-exams/start',{'school':'cau-giay','year':2025,'kind':'official','requestKey':'free-'+secrets.token_hex(12)})['exam']
  self.assertFalse(any(q.get('assessment')for q in r['questions']))
  with api.connect(self.path,True)as db:
   row=db.execute('SELECT * FROM school_exam_attempts WHERE id=?',(r['attemptId'],)).fetchone();p=json.loads(row['snapshot'])
   profiles=schools.learning_manifest()['questions']
   self.assertTrue(all(q['requiresExplanation']==profiles[q['id']]['requiresExplanation']for q in p['questions']))
   self.assertFalse(ai.wallet_eligible(db,'school',row['id'],sid));ai.school_enqueue(db,row)
   self.assertFalse(ai.jobs(db,'school',row['id']))
   # A stale job from before the correction cannot revive free AI via a worker/API.
   ai.enqueue(db,'school',row['id'],sid,[self.question()],['8+5=13']);job=dict(ai.jobs(db,'school',row['id'])[0])
   result={'questions':[{}]};ai.attach(db,'school',row['id'],result);self.assertNotIn('aiAssessment',result)
   self.assertFalse(ai.history_states(db,sid,'school'))
   db.execute("UPDATE practice_ai_jobs SET state='done'WHERE id<>?",(job['id'],))
   with self.assertRaises(api.APIError)as e:ai.dispatch(c,db,api.read_session(c,db),'POST','/api/v1/practice-ai/jobs/'+job['id']+'/retry',{'confirmed':True})
   self.assertEqual(e.exception.status,404)
  with patch.object(ai,'paid',side_effect=AssertionError('Free must not call paid')):
   self.assertFalse(ai.step(self.path,grade=lambda *_:None,job_id='0'*32))
   with self.assertRaises(ai.JobError):ai.process(self.path,job,grade=lambda *_:None)

 def test_free_old_overlay_is_projected_back_without_rewriting_answers(self):
  with api.connect(self.path)as db:p=schools.learning_paper(next(p for p in schools.load(db)if p['id']=='cg-2025'))
  changed=a.school_paper(p);self.assertTrue(changed['questions'][8]['requiresExplanation'])
  restored=a.free_school_paper(changed);self.assertEqual(restored['questions'][8]['answerFields'],p['questions'][8]['answerFields']);self.assertEqual(restored['questions'][8]['requiresExplanation'],p['questions'][8]['requiresExplanation'])
  self.assertFalse(any(q.get('assessment')for q in restored['questions']))

 def essay(self,c,sid,no_answer=False):
  eid=int(c.call('exams',{'requestKey':secrets.token_hex(12),'count':3,'topic':'decimal'})['exam']['id'])
  with api.connect(self.path,True)as db:
   def clone(table,row,changes):
    values={k:row[k]for k in row.keys()if k!='id'};values.update(changes);keys=list(values)
    return db.execute('INSERT INTO '+table+'('+','.join(keys)+')VALUES('+','.join('?'for _ in keys)+')',list(values.values())).lastrowid
   item=db.execute('SELECT v.*FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?AND i.position=1',(eid,)).fetchone();rule=json.loads(item['grading_rule_json']);rule.update(responseType='essay',maxPoints='2',hasFinalAnswer=not no_answer)
   version=clone('question_versions',item,{'revision':db.execute('SELECT max(revision)+1 FROM question_versions WHERE question_id=?',(item['question_id'],)).fetchone()[0],'grading_rule_json':api.packed(rule)})
   original=db.execute('SELECT *FROM exams WHERE id=?',(eid,)).fetchone();target=clone('exams',original,{'exam_code':'ESSAY-'+secrets.token_hex(8),'status':'draft'})
   for r in db.execute('SELECT *FROM exam_items WHERE exam_id=?ORDER BY position',(eid,)).fetchall():
    values=dict(r);values['exam_id']=target
    if values['position']==1:values['question_version_id']=version
    db.execute('INSERT INTO exam_items('+','.join(values)+')VALUES('+','.join('?'for _ in values)+')',list(values.values()))
   db.execute("UPDATE exams SET status='published'WHERE id=?",(target,));attempt=db.execute('SELECT *FROM exam_attempts WHERE exam_id=?',(eid,)).fetchone();clone('exam_attempts',attempt,{'exam_id':target,'request_key':secrets.token_hex(12)})
   self.pay(db,sid,target)
   from backend.practice_sessions import register
   register(db,'main',target,sid,attempt['due_at'],3600000)
  return target,str(rule['answer'])

 def test_wrong_final_answer_with_explanation_queues_only_authored_essay(self):
  c,sid=self.student();eid,expected=self.essay(c,sid)
  c.call(f'exams/{eid}/answers',{'position':1,'answer':'wrong','explanation':'Em trình bày. '*100})
  saved=c.call(f'exams/{eid}')['exam'];self.assertTrue(saved['questions'][0]['isEssay']);self.assertTrue(saved['questions'][0]['hasFinalAnswer']);self.assertEqual(saved['answers']['1'],'wrong');self.assertIn('Em trình bày.',saved['explanations']['1'])
  result=c.call(f'exams/{eid}/submit',{})['exam'];self.assertEqual(result['aiAssessment']['label'],'Đang chờ chấm');self.assertIsNone(result['score'])
  with api.connect(self.path,True)as db:
   row=api.owned_attempt(db,api.read_session(c,db),eid);jobs=ai.jobs(db,'main',row['id']);self.assertEqual(len(jobs),1);job=dict(jobs[0]);self.assertNotIn('Đáp số:',job['submission_text']);self.assertEqual(job['submission_text'],('Em trình bày. '*100).strip())
   with self.assertRaises(sqlite3.IntegrityError):db.execute('UPDATE practice_essay_drafts SET explanation=?WHERE attempt_id=?',('changed',row['id']))
   db.execute("UPDATE practice_ai_jobs SET state='done',result_json=?WHERE id=?",(api.packed({'score':6,'provider':'openai','status':'done','earnedPoints':'1.2','maxPoints':'2'}),job['id']))
  reviewed=c.call(f'exams/{eid}')['exam'];self.assertEqual(reviewed['questions'][0]['earnedPoints'],'1.2');self.assertIsNotNone(reviewed['score'])

 def test_correct_final_answer_still_queues_explanation_for_ai(self):
  c,sid=self.student();eid,expected=self.essay(c,sid)
  c.call(f'exams/{eid}/answers',{'position':1,'answer':expected,'explanation':'Bài giải có thể chưa hoàn chỉnh.'})
  result=c.call(f'exams/{eid}/submit',{})['exam'];self.assertIn('aiAssessment',result);self.assertIsNone(result['questions'][0]['correct']);self.assertEqual(len(result['aiAssessment']['jobs']),1);self.assertIsNone(result['score'])

 def test_no_final_answer_requires_written_content_and_blank_is_wrong_without_ai(self):
  c,sid=self.student();eid,_=self.essay(c,sid,True);opened=c.call(f'exams/{eid}')['exam'];self.assertFalse(opened['questions'][0]['hasFinalAnswer'])
  result=c.call(f'exams/{eid}/submit',{})['exam'];self.assertEqual(result['score'],0);self.assertFalse(result['questions'][0]['correct']);self.assertNotIn('aiAssessment',result)
  eid,_=self.essay(c,sid,True);c.call(f'exams/{eid}/answers',{'position':1,'answer':'','explanation':'Em giải thích quan hệ giữa các dữ kiện.'})
  result=c.call(f'exams/{eid}/submit',{})['exam'];self.assertEqual(len(result['aiAssessment']['jobs']),1)

 def test_unmarked_wallet_question_cannot_create_ai_by_posting_explanation(self):
  c,sid=self.student();eid=int(c.call('exams',{'requestKey':secrets.token_hex(12),'count':3,'topic':'decimal'})['exam']['id'])
  with api.connect(self.path,True)as db:self.pay(db,sid,eid)
  with self.assertRaises(api.APIError)as e:c.call(f'exams/{eid}/answers',{'position':1,'answer':'13','explanation':'Forged essay flag'})
  self.assertEqual(e.exception.status,403)

 def test_file_only_essay_is_scoped_immutable_and_ocr_confirmed(self):
  import io,base64
  from PIL import Image
  c,sid=self.student();other,_=self.student();eid,_=self.essay(c,sid,True)
  raw=io.BytesIO();Image.new('RGB',(32,32),'white').save(raw,format='PNG');body={'position':1,'filename':'bai.png','mime':'image/png','data':base64.b64encode(raw.getvalue()).decode(),'revision':0,'requestKey':'file-'+secrets.token_hex(12)}
  r=c.call(f'practice-ai/exams/{eid}/files',body)['exam'];self.assertEqual(len(r['questions'][0]['attachments']),1);fid=r['questions'][0]['attachments'][0]['id']
  self.assertEqual(c.call(f'practice-ai/exams/{eid}/files/{fid}')['contentType'],'image/png')
  with self.assertRaises(api.APIError):other.call(f'practice-ai/exams/{eid}/files/{fid}')
  result=c.call(f'exams/{eid}/submit',{})['exam'];self.assertEqual(len(result['aiAssessment']['jobs']),1)
  with self.assertRaises(api.APIError)as e:c.call(f'practice-ai/exams/{eid}/files/{fid}/remove',{'revision':1})
  self.assertEqual(e.exception.status,409)
  with api.connect(self.path)as db:
   row=api.owned_attempt(db,api.read_session(c,db),eid);job=dict(ai.jobs(db,'main',row['id'])[0])
  with patch.object(ai,'paid',side_effect=lambda database,job,op,content,action:action()):
   state,_,transcript=ai.process(self.path,job,grade=lambda *_:None,ocr=lambda *_:{'text':'Bài giải viết tay','uncertain':True})
  self.assertEqual(state,'confirm');self.assertIn('Bài giải viết tay',transcript['text'])

 def test_wallet_export_without_explanation_keeps_normal_scoring(self):
  c,sid=self.student();eid=int(c.call('exams',{'requestKey':secrets.token_hex(12),'count':3,'topic':'decimal'})['exam']['id'])
  with api.connect(self.path,True)as db:self.pay(db,sid,eid)
  result=c.call(f'exams/{eid}/submit',{})['exam'];self.assertNotIn('aiAssessment',result);self.assertEqual(result['score'],0)

 def test_wallet_label_without_spend_is_not_authorization(self):
  c,sid=self.student()
  with api.connect(self.path,True)as db:
   snapshot={'kind':'official','practiceWallet':'exam_school','questions':[self.question()]};identity='forged-free-'+secrets.token_hex(8)
   db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at)VALUES(?,?,?,?,?,?,?,?)',(identity,sid,identity,'forged',api.packed(snapshot),'[""]',api.stamp(),'2099-01-01T00:00:00Z'))
   ledger.grant(db,sid,'exam_school',identity,1,'2020-01-01T00:00:00Z');ledger.spend(db,sid,'exam_school','school:'+identity,1,api.stamp())
   self.assertFalse(ai.wallet_eligible(db,'school',identity,sid))
