"""One history card per lineage and official AI without a wallet debit."""
import json,secrets,unittest,copy
from pathlib import Path
from unittest.mock import patch
from backend import platform_api as api,practice_ai as ai,history_projection as history,school_catalogue as schools,practice_review
import test_practice_ai as f

class OfficialAIAndRetakeTests(unittest.TestCase):
 setUpClass=classmethod(f.PracticeAITests.setUpClass.__func__)
 tearDownClass=classmethod(f.PracticeAITests.tearDownClass.__func__)
 student=f.PracticeAITests.student
 def official(self,submitted=False,answer='8 + 5 = 13'):
  client,sid=self.student();identity=secrets.token_hex(16);key='official-'+identity
  q={'id':key+'-q1','label':'Câu 1','responseMode':'essay','requiresExplanation':True,'maxPoints':'2','problem':'Tính 8 + 5 và giải thích.','answer':'13','steps':['8 + 5 = 13.'],'method':'Cộng.','status':'solved'}
  paper={'id':key,'title':'Đề chính thức QA','kind':'official','school':'cau-giay','year':2021,'duration':60,'questions':[q],'pages':[],'source':{}}
  with api.connect(self.path,True)as db:
   db.execute('INSERT INTO school_paper_versions VALUES(?,?,?,?,?,?,?,?)',(key+'-r1',key,1,'official','cau-giay',2021,api.packed({k:v for k,v in paper.items()if k!='questions'}),key))
   db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(identity,sid,key,key,api.packed(paper),api.packed([answer]if submitted else['']),api.stamp(),'2099-01-01T00:00:00Z',api.stamp()if submitted else None))
   from backend.practice_sessions import register
   register(db,'school',identity,sid,'2099-01-01T00:00:00Z',3600000)
  return client,sid,identity
 def test_official_submit_queues_without_spending_wallet_and_grades_once(self):
  client,sid,identity=self.official();saved=client.call('school-exams/attempts/'+identity+'/submit',{'answers':['8 + 5 = 13'],'revision':0})['exam']
  self.assertEqual(len(saved['aiAssessment']['jobs']),1)
  with api.connect(self.path)as db:
   self.assertFalse(ai.wallet_eligible(db,'school',identity,sid));self.assertTrue(ai.eligible(db,'school',identity,sid));self.assertEqual(db.execute('SELECT count(*)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],0)
  calls=[]
  with patch.object(ai,'paid',side_effect=lambda db,j,op,content,action:action()):
   grade=lambda *_:calls.append(1)or{'provider':'openai','status':'done','score':10,'summary':'Đúng.'}
   self.assertTrue(ai.step(self.path,job_id=saved['aiAssessment']['jobs'][0]['id'],grade=grade));self.assertFalse(ai.step(self.path,job_id=saved['aiAssessment']['jobs'][0]['id'],grade=grade))
  result=client.call('school-exams/attempts/'+identity)['exam'];self.assertEqual(result['reviewScore'],10);self.assertEqual(calls,[1])
 def test_old_submitted_work_recovers_only_by_owned_idempotent_post(self):
  client,sid,identity=self.official(submitted=True);other,_=self.student()
  shown=client.call('school-exams/attempts/'+identity)['exam'];self.assertEqual(shown['aiAssessment']['state'],'preparing')
  with api.connect(self.path)as db:self.assertEqual(ai.jobs(db,'school',identity),[])
  path='practice-ai/school/'+identity+'/prepare'
  with self.assertRaises(api.APIError):other.call(path,{})
  for _ in range(2):self.assertTrue(client.call(path,{})['accepted'])
  with api.connect(self.path)as db:
   self.assertEqual(len(ai.jobs(db,'school',identity)),1);self.assertEqual(db.execute('SELECT answers FROM school_exam_attempts WHERE id=?',(identity,)).fetchone()[0],api.packed(['8 + 5 = 13']))
 def test_free_official_does_not_create_ai_or_expose_recovery(self):
  client,sid,identity=self.official(submitted=True)
  with api.connect(self.path,True)as db:
   db.execute('UPDATE accounts SET vip_expires_at=NULL WHERE id=(SELECT account_id FROM students WHERE id=?)',(sid,));self.assertFalse(ai.eligible(db,'school',identity,sid))
  with patch.object(schools,'learning_manifest',return_value={'version':'synthetic','questions':{}}):
   result=client.call('school-exams/attempts/'+identity)['exam']
  self.assertNotIn('aiAssessment',result)
  with self.assertRaises(api.APIError):client.call('practice-ai/school/'+identity+'/prepare',{})
 def test_school_retake_replaces_the_card_and_keeps_both_submissions(self):
  client,sid,identity=self.official(submitted=True,answer='0');session=None
  with api.connect(self.path)as db:session=dict(api.read_session(client,db));before=db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(identity,)).fetchone();before=tuple(before)
  retry=client.call('school-exams/attempts/'+identity+'/retake',{'requestKey':secrets.token_hex(16)})['exam'];new=retry['attemptId'];self.assertNotEqual(new,identity)
  with api.connect(self.path)as db:
   self.assertEqual([r['id']for r in history.page(db,session,'pending')['items']],[new]);self.assertEqual(history.page(db,session,'completed')['items'],[])
  client.call('school-exams/attempts/'+new+'/submit',{'answers':['0'],'revision':retry['revision']})
  with api.connect(self.path)as db:
   rows=history.page(db,session,'completed')['items'];self.assertEqual([r['id']for r in rows],[new]);self.assertEqual(tuple(db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(identity,)).fetchone()),before)
   self.assertEqual(db.execute('SELECT count(*)FROM school_exam_attempts WHERE student_id=?',(sid,)).fetchone()[0],2)
 def test_main_retake_replaces_card_even_when_timestamps_match(self):
  client,sid=self.student();exam=client.call('exams',{'requestKey':secrets.token_hex(12),'count':3,'topic':'decimal'})['exam'];client.call('exams/'+exam['id']+'/submit',{})
  retry=client.call('exams/'+exam['id']+'/retake',{'requestKey':secrets.token_hex(12)})['exam'];client.call('exams/'+retry['id']+'/submit',{})
  with api.connect(self.path)as db:
   session=api.read_session(client,db);rows=history.page(db,session,'completed')['items'];self.assertEqual([r['id']for r in rows],[retry['id']]);self.assertEqual(db.execute('SELECT count(*)FROM exam_attempts WHERE student_id=?',(sid,)).fetchone()[0],2)
 def test_same_title_independent_exports_and_foreign_student_do_not_merge(self):
  client,sid,identity=self.official(submitted=True,answer='0');other,other_sid,other_id=self.official(submitted=True,answer='0');new=secrets.token_hex(16)
  with api.connect(self.path,True)as db:
   row=db.execute('SELECT *FROM school_exam_attempts WHERE id=?',(identity,)).fetchone()
   db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(new,sid,new,row['paper_id'],row['snapshot'],row['answers'],api.stamp(),row['due_at'],api.stamp()))
  with api.connect(self.path)as db:
   own=history.page(db,api.read_session(client,db),'completed')['items'];foreign=history.page(db,api.read_session(other,db),'completed')['items']
   self.assertEqual({r['id']for r in own},{identity,new});self.assertEqual([r['id']for r in foreign],[other_id])

@unittest.skipUnless((schools.D/'catalogue-all.json').exists(),'Private official paper requires release QA.')
class CauGiay2021Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  f.PracticeAITests.setUpClass.__func__(cls)
  with api.connect(cls.path,True)as db:schools.initialize(db)
 tearDownClass=classmethod(f.PracticeAITests.tearDownClass.__func__)
 student=f.PracticeAITests.student
 def test_question12_has_source_context_rubric_and_recoverable_numeric_ai_score(self):
  client,sid=self.student();paper=client.call('school-exams/start',{'kind':'official','school':'cau-giay','year':2021,'requestKey':secrets.token_hex(12)})['exam']
  answer='Do mỗi lần thay đổi hộp thêm 2 hoặc bớt 1 viên bi nên số dư khi chia số bi của mỗi hộp cho 3 sau mỗi lần thay đổi sẽ thay đổi theo thứ tự 0->2->1->0.\nVì vậy để mỗi hộp có 11 viên bi thì ban đầu số bi mỗi hộp phải có cùng số dư khi chia cho 3. Mà số bi ban đầu mỗi hộp là 8, 15, 10 có số dư khi chia cho 3 lần lượt là 2, 0, 1. Vì vậy không thể xảy ra trường hợp 3 hộp cùng có 11 viên bi.'
  values=['']*len(paper['questions']);q=paper['questions'][11]
  if q.get('answerFields'):values[11]=api.packed({f['id']:answer if f['kind']=='explanation'else''for f in q['answerFields']})
  else:values[11]=answer
  result=client.call('school-exams/attempts/'+paper['attemptId']+'/submit',{'answers':values,'revision':paper['revision']})['exam'];jobs=result['aiAssessment']['jobs'];self.assertEqual(len(jobs),1);self.assertEqual(jobs[0]['position'],11)
  with api.connect(self.path)as db:
   job=ai.jobs(db,'school',paper['attemptId'])[0];snapshot=json.loads(job['snapshot_json']);self.assertIn('hai hộp',snapshot['rubric']['prompt']);self.assertTrue(snapshot['rubric']['rubric'])
   # The user now authorizes the existing school matrix for missing source
   # part weights: this is one of two equal parts of a two-point question.
   self.assertEqual(float(snapshot['assessment']['maxPoints']),1)
   self.assertEqual(snapshot['assessment']['scoringBasis']['basis'],'source-and-school-matrix')
  with patch.object(ai,'paid',side_effect=lambda db,j,op,content,action:action()):ai.step(self.path,job_id=jobs[0]['id'],grade=lambda *_:{'provider':'openai','status':'done','score':10,'summary':'Lập luận bất biến số dư đúng.'})
  result=client.call('school-exams/attempts/'+paper['attemptId'])['exam'];self.assertEqual(result['questions'][11]['aiFeedback']['result']['score'],10);self.assertEqual(result['aiAssessment']['state'],'done');self.assertEqual(result['reviewScore'],1)
  rows=client.call('practice-history?status=completed')['items'];self.assertEqual(next(r for r in rows if r['id']==paper['attemptId'])['score'],1)

if __name__=='__main__':unittest.main()
