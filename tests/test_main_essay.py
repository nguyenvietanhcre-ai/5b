import json,unittest,secrets
import test_practice_ai as fixtures
from backend import platform_api as api,practice_ai as ai

class MainEssayTests(unittest.TestCase):
 setUpClass=classmethod(fixtures.PracticeAITests.setUpClass.__func__)
 tearDownClass=classmethod(fixtures.PracticeAITests.tearDownClass.__func__)
 student=fixtures.PracticeAITests.student
 def test_exported_main_exam_queues_only_essay_and_keeps_score_pending(self):
  client,sid=self.student()
  created=client.call('exams',{'requestKey':secrets.token_hex(12),'count':3,'topic':'decimal'})['exam']
  with api.connect(self.path,True)as db:
   def clone(table,row,changes):
    values={k:row[k]for k in row.keys()if k!='id'};values.update(changes);keys=list(values)
    return db.execute('INSERT INTO '+table+'('+','.join(keys)+')VALUES('+','.join('?'for _ in keys)+')',[values[k]for k in keys]).lastrowid
   item=db.execute('SELECT v.*FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?AND i.position=1',(created['id'],)).fetchone();rule=json.loads(item['grading_rule_json']);rule.update(responseType='essay',requiresExplanation=True,maxPoints='2')
   version=clone('question_versions',item,{'revision':item['revision']+1,'grading_rule_json':json.dumps(rule)})
   original=created['id'];exam=db.execute('SELECT * FROM exams WHERE id=?',(original,)).fetchone();new_id=clone('exams',exam,{'exam_code':'AI-'+secrets.token_hex(6),'status':'draft'})
   for row in db.execute('SELECT *FROM exam_items WHERE exam_id=?ORDER BY position',(original,)).fetchall():
    values=dict(row);values['exam_id']=new_id
    if row['position']==1:values['question_version_id']=version
    db.execute('INSERT INTO exam_items('+','.join(values)+')VALUES('+','.join('?'for _ in values)+')',list(values.values()))
   db.execute("UPDATE exams SET status='published' WHERE id=?",(new_id,))
   attempt=db.execute('SELECT * FROM exam_attempts WHERE exam_id=?',(original,)).fetchone();key='synthetic-'+secrets.token_hex(12);clone('exam_attempts',attempt,{'exam_id':new_id,'request_key':'member:'+key})
   from backend import entitlement_ledger as ledger
   ledger.grant(db,sid,'exam_general',key,1,'2020-01-01T00:00:00Z');ledger.spend(db,sid,'exam_general','export:'+key,1,api.stamp())
   db.execute('INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at) VALUES(?,?,?,?,?,?,?)',(sid,key,'synthetic','exam_general',1,api.packed({'examId':new_id,'count':3}),api.stamp()))
   from backend.practice_sessions import register
   register(db,'main',new_id,sid,attempt['due_at'],3600000);created['id']=str(new_id)
  opened=client.call('exams/'+created['id'])['exam'];self.assertEqual(opened['questions'][0]['responseMode'],'essay')
  client.call('exams/'+created['id']+'/answers',{'position':1,'answer':'0','explanation':'Em trình bày cách tính như sau. '*100})
  result=client.call('exams/'+created['id']+'/submit',{})['exam'];self.assertIsNone(result['score']);self.assertEqual(result['aiAssessment']['label'],'Đang chờ chấm')
  with api.connect(self.path)as db:
   attempt=api.owned_attempt(db,api.read_session(client,db),int(created['id']));self.assertEqual(len(ai.jobs(db,'main',attempt['id'])),1)
   state=ai.history_states(db,sid,'main');self.assertEqual(state[created['id']]['aiStatus']['label'],'Đang chờ chấm');self.assertIsNone(state[created['id']]['score'])
