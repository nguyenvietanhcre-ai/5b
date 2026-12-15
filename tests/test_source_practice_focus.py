import copy,json,secrets,unittest
from unittest.mock import patch
from backend import platform_api as api,practice_exports,question_feedback,practice_focus
from test_cdnc_main_integration import CDNCMainIntegration

class SourcePracticeFocusTests(CDNCMainIntegration):
 def source(self,client=None,sid=None,*,submitted=True,issue=False):
  client,sid=(client,sid)if client else self.student()
  identity=secrets.token_hex(16);qid='source-'+identity
  with api.connect(self.path,True)as db:
   session=dict(api.read_session(client,db))
   db.execute("INSERT OR IGNORE INTO learning_skills VALUES('clc-kt','Khử và thay thế',5,'[]','',3,80,1,?)",(api.stamp(),))
   db.execute('INSERT INTO learning_question_tags VALUES(?,?,?,?,?,?,?)',('school:'+qid,'source:'+qid,'["clc-kt"]','','',None,api.stamp()))
   q={'id':qid,'problem':'Dùng phương pháp khử để tính kết quả.','method':'Khử và thay thế','difficulty':2,'status':'source_issue'if issue else'solved','source':{}}
   db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(identity,sid,secrets.token_hex(12),'qa-source',api.packed({'questions':[q],'title':'Đề QA','school':'cau-giay'}),'[]',api.stamp(),api.stamp(),api.stamp()if submitted else None))
  return client,sid,session,{'provider':'school','attemptId':identity,'position':1}
 def test_owned_source_opens_focused_practice_and_retry_debits_once(self):
  client,sid,session,ref=self.source();context=client.call('question-feedback/context',{'reference':ref});self.assertTrue(context['canPractice']);self.assertEqual(context['level'],'+1');self.assertEqual(context['kind'],'question_advanced')
  body={k:context[k]for k in ['kind','topic','level','focus']};body.update(count=1,requestKey=secrets.token_hex(12))
  quote=client.call('practice-wallet-quote',{'target':'practice-exports','criteria':{k:v for k,v in body.items()if k!='requestKey'}})['quote'];body['walletConfirmation']=quote
  first=client.call('practice-exports',body)['exam'];second=client.call('practice-exports',body)['exam'];self.assertEqual(first['id'],second['id'])
  with api.connect(self.path)as db:
   self.assertEqual(db.execute('SELECT sum(quantity)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],1)
   stored=json.loads(db.execute('SELECT payload_json FROM entitlement_issues_v1 WHERE student_id=?',(sid,)).fetchone()[0]);self.assertEqual(stored['focus'],ref)
   meta=practice_exports.pool(db,5,'question_advanced',level='+1',topic=context['topic']);self.assertEqual(len(practice_focus.filter_versions(db,session,ref,meta,context['topic'])),2)
  changed=copy.deepcopy(body);changed['focus']['position']=2
  with self.assertRaises(api.APIError):client.call('practice-exports',changed)
 def test_source_ownership_pending_grading_and_changed_scope_do_not_debit(self):
  client,sid,session,ref=self.source(submitted=False)
  with self.assertRaises(api.APIError):client.call('question-feedback/context',{'reference':ref})
  other,other_sid=self.student()
  with self.assertRaises(api.APIError):other.call('question-feedback/context',{'reference':ref})
  client,sid,session,ref=self.source(issue=True);self.assertFalse(client.call('question-feedback/context',{'reference':ref})['canPractice'])
  with self.assertRaises(api.APIError):client.call('practice-exports',{'kind':'question_advanced','topic':'native:CD01_04','focus':ref,'level':'+1','count':1,'requestKey':secrets.token_hex(12)})
  with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],0)
 def test_semantic_tags_follow_core_across_variants_without_rewriting_staff_tags(self):
  from backend import cdnc_bank,cdnc_variants,learning_journey
  with api.connect(self.path,True)as db:
   core=cdnc_bank.candidate_ids(db,5)[0];child=cdnc_variants.append(db,core,{'id':'qa-tag-fill','type':'FILL','level':'+1','status':'ready','review_note':'Giữ nguyên đáp số và dữ kiện của câu gốc.'})
   a=learning_journey.tag(db,'version:'+str(core));b=learning_journey.tag(db,'version:'+str(child));self.assertEqual(a['canonical_key'],b['canonical_key']);self.assertIn('clc-kt',json.loads(a['skills_json']))
   db.execute('INSERT INTO learning_question_tags VALUES(?,?,?,?,?,?,?)',('version:'+str(core),'staff-explicit','[]','','',None,api.stamp()));self.assertEqual(learning_journey.tag(db,'version:'+str(core))['canonical_key'],'staff-explicit')
