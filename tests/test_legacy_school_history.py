"""Legacy one-field answers stay readable after an optional AI explanation."""
import copy,json,secrets,unittest
from unittest.mock import patch
from backend import platform_api as api,school_catalogue as schools,practice_assessment as assessment,history_projection as history,practice_ai as ai
import test_practice_ai as fixtures

class LegacySchoolHistoryTests(unittest.TestCase):
 setUpClass=classmethod(fixtures.PracticeAITests.setUpClass.__func__)
 tearDownClass=classmethod(fixtures.PracticeAITests.tearDownClass.__func__)
 student=fixtures.PracticeAITests.student

 def legacy(self,submitted=True,answer='13'):
  client,sid=self.student();identity=secrets.token_hex(16);key='legacy-'+identity
  q={'id':key+'-q1','label':'Câu 1','responseMode':'typed','requiresExplanation':False,'originalLabel':'Câu 7','originalPosition':7,'difficulty':3,'difficultyLabel':'Vận dụng','section':'answers','answerInstruction':'Nhập đáp số.','answerFields':[{'id':'answer','label':'Đáp số','kind':'short','unit':'','auto':True,'expected':'13'}],'grading':{'mode':'fields'},'maxPoints':'2','problem':'Tính 8 + 5.','answer':'13','steps':['8 + 5 = 13.'],'method':'Cộng.','status':'solved'}
  paper={'id':key,'title':'Đề cũ QA','kind':'official','school':'cau-giay','year':2021,'duration':60,'questions':[q],'pages':[],'source':{}}
  with api.connect(self.path,True)as db:
   db.execute('INSERT INTO school_paper_versions VALUES(?,?,?,?,?,?,?,?)',(key+'-r1',key,1,'official','cau-giay',2021,api.packed({k:v for k,v in paper.items()if k!='questions'}),key))
   db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(identity,sid,key,key,api.packed(paper),api.packed([answer]),api.stamp(),'2099-01-01T00:00:00Z',api.stamp()if submitted else None))
   from backend.practice_sessions import register
   register(db,'school',identity,sid,'2099-01-01T00:00:00Z',3600000)
  overlay=patch.object(assessment,'manifest',return_value={q['id']:{'classification':'essay','maxPoints':'2'}});overlay.start();self.addCleanup(overlay.stop)
  return client,sid,identity,paper

 def test_scalar_and_json_short_answers_survive_optional_explanation(self):
  _,_,_,paper=self.legacy();original=copy.deepcopy(paper);q=assessment.school_paper(paper)['questions'][0]
  for value in ('13','0','13,5','2/7','x',' 13 '):
   self.assertEqual(schools.response_values(q,value),{'answer':value,'explanation':''})
  for value,expected in [('{"answer":"13"}',{'answer':'13','explanation':''}),('{"answer":"13","explanation":"8 + 5 = 13"}',{'answer':'13','explanation':'8 + 5 = 13'})]:
   self.assertEqual(schools.response_values(q,value),expected)
  self.assertEqual(paper,original)

 def test_history_and_reopen_preserve_submitted_answers_snapshot_and_ai(self):
  client,sid,identity,_=self.legacy()
  with api.connect(self.path)as db:
   before=tuple(db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(identity,)).fetchone());jobs=ai.jobs(db,'school',identity)
  with patch.object(ai,'paid',side_effect=AssertionError('History must not call AI')):
   for _ in range(2):
    result=client.call('practice-history?status=completed');self.assertEqual([r['id']for r in result['items']],[identity])
    exam=client.call('school-exams/attempts/'+identity)['exam'];self.assertEqual(exam['answers'],['13']);self.assertEqual(exam['questions'][0]['answerValues'],{'answer':'13','explanation':''})
  with api.connect(self.path)as db:
   self.assertEqual(tuple(db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(identity,)).fetchone()),before);self.assertEqual(ai.jobs(db,'school',identity),jobs)

 def test_old_draft_submit_updates_history_and_retake_still_has_one_card(self):
  client,sid,identity,_=self.legacy(submitted=False)
  with api.connect(self.path,True)as db:db.execute('UPDATE school_exam_attempts SET answers=?WHERE id=?',(api.packed(['0']),identity))
  shown=client.call('school-exams/attempts/'+identity)['exam'];self.assertEqual(shown['questions'][0]['answerValues']['answer'],'0')
  saved=client.call('school-exams/attempts/'+identity+'/submit',{'answers':['{"answer":"0","explanation":"8 + 5 = 13. Em trình bày cách cộng."}'],'revision':shown['revision']})['exam'];job=saved['aiAssessment']['jobs'][0]
  with api.connect(self.path,True)as db:
   db.execute("UPDATE practice_ai_jobs SET state='done',result_json=?WHERE id=?",(api.packed({'score':6,'provider':'openai','status':'done','earnedPoints':'1.2','maxPoints':'2','summary':'QA cached feedback.'}),job['id']))
  result=client.call('practice-history?status=completed');self.assertEqual([r['id']for r in result['items']],[identity]);self.assertEqual(result['items'][0]['score'],6)
  retried=client.call('school-exams/attempts/'+identity+'/retake',{'requestKey':secrets.token_hex(12)})['exam'];new=retried['attemptId']
  client.call('school-exams/attempts/'+new+'/submit',{'answers':[''],'revision':retried['revision']})
  result=client.call('practice-history?status=completed');self.assertEqual([r['id']for r in result['items']],[new])
  old=client.call('school-exams/attempts/'+identity)['exam'];self.assertEqual(old['questions'][0]['aiFeedback']['result']['score'],6)
  other,_=self.student();self.assertEqual(other.call('practice-history?status=completed')['items'],[])
  with self.assertRaises(api.APIError):other.call('school-exams/attempts/'+identity)

 def test_multiple_short_fields_unknown_keys_and_limits_remain_strict(self):
  _,_,_,p=self.legacy();q=assessment.school_paper(p)['questions'][0]
  for answer in ('{"answer":"13","extra":"injected"}','{"answer":13}','{"explanation":"proof only"}','x'*2001):
   with self.assertRaises(api.APIError):schools.response_values(q,answer)
  multi=copy.deepcopy(q);multi['answerFields'].append({**q['answerFields'][0],'id':'second'})
  with self.assertRaises(api.APIError):schools.response_values(multi,'13')
  proof=copy.deepcopy(q);proof['answerFields']=[q['answerFields'][1]]
  with self.assertRaises(api.APIError):schools.response_values(proof,'plain proof')

if __name__=='__main__':unittest.main()
