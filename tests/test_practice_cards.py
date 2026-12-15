import io,json,secrets,unittest
from unittest.mock import patch
from backend import platform_api as api,school_catalogue as schools,entitlement_ledger as ledger
from backend.practice_wallet_quote import quote,check
import test_practice_ai as f
import test_platform_api as fixtures

@unittest.skipUnless((schools.D/'catalogue-all.json').exists(), 'Private school papers require release QA.')
class PracticeCardsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  f.PracticeAITests.setUpClass.__func__(cls)
  with api.connect(cls.path,True)as db:schools.initialize(db)
 tearDownClass=classmethod(f.PracticeAITests.tearDownClass.__func__)
 def user(self,grade=5,tier='Free'):
  c=fixtures.Client(self.server)
  with patch.object(api,'ITERATIONS',1000):
   s=c.call('auth/register',{'login':'cards-'+secrets.token_hex(8),'password':'QA-password-123','name':'Bạn QA','birthYear':api.academic()[0]-grade-5})
  aid=s['account']['id']
  with api.connect(self.path,True)as db:
   if tier!='Free':db.execute('UPDATE accounts SET '+('vip_plus_expires_at'if tier=='VIP+'else'vip_expires_at')+"='2099-01-01T00:00:00Z'WHERE id=?",(aid,))
   session=dict(api.read_session(c,db))
  return c,session
 def test_official_every_grade_tier_no_wallet_and_owned_history(self):
  for grade in range(1,6):
   for tier in('Free','VIP','VIP+'):
    with self.subTest(grade=grade,tier=tier):
     c,s=self.user(grade,tier);sid=s['student_id'];key=secrets.token_hex(12)
     catalogue=c.call('practice-catalogue');self.assertTrue(any(p['id']=='cau-giay'and 2025 in p['years']for p in catalogue['schools']))
     body={'kind':'official','school':'cau-giay','year':2025,'requestKey':key}
     e=c.call('school-exams/start',body)['exam'];self.assertEqual(c.call('school-exams/start',body)['exam']['attemptId'],e['attemptId'])
     self.assertFalse(any('answer'in q or 'steps'in q for q in e['questions']))
     done=c.call('school-exams/attempts/'+e['attemptId']+'/submit',{'answers':['']*len(e['questions']),'revision':e['revision']})['exam']
     self.assertTrue(done['submitted']);self.assertEqual(done.get('solutionMode')=='summary',tier=='Free')
     with api.connect(self.path)as db:
      self.assertEqual(db.execute('SELECT count(*)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],0)
      self.assertEqual(db.execute('SELECT count(*)FROM practice_ai_jobs WHERE student_id=?',(sid,)).fetchone()[0],0)
     self.assertTrue(any(p['id']==e['attemptId']for p in c.call('practice-catalogue')['schoolHistory']))
     self.assertTrue(c.call('school-exams/attempts/'+e['attemptId']+'/pdf-solutions')['_binary'].startswith(b'%PDF'))
 def test_official_summary_rechecks_membership_without_snapshot_rewrite(self):
  c,s=self.user();original=schools.learning_paper
  def pinned_fixture(p):
   result=original(p);result['questions'][0]['steps']=['PRIVATE_DETAIL_SENTINEL'];return result
  with patch.object(schools,'learning_paper',side_effect=pinned_fixture):e=c.call('school-exams/start',{'kind':'official','school':'cau-giay','year':2025,'requestKey':secrets.token_hex(12)})['exam']
  c.call('school-exams/attempts/'+e['attemptId']+'/submit',{'answers':['']*len(e['questions']),'revision':e['revision']})
  before=None
  from pypdf import PdfReader
  for paid in(False,True,False):
   with api.connect(self.path,True)as db:
    db.execute('UPDATE accounts SET vip_expires_at=?WHERE id=?',('2099-01-01T00:00:00Z'if paid else None,s['account_id']))
    snapshot=db.execute('SELECT snapshot FROM school_exam_attempts WHERE id=?',(e['attemptId'],)).fetchone()[0]
    if before is None:before=snapshot
    self.assertEqual(snapshot,before)
   result=c.call('school-exams/attempts/'+e['attemptId'])
   self.assertEqual('PRIVATE_DETAIL_SENTINEL'in json.dumps(result),paid)
   raw=c.call('school-exams/attempts/'+e['attemptId']+'/pdf-solutions')['_binary'];text='\n'.join(p.extract_text()for p in PdfReader(io.BytesIO(raw)).pages)
   self.assertEqual('PRIVATE_DETAIL_SENTINEL'in text,paid)
   self.assertIn('Lời giải chi tiết'if paid else'Giải tóm tắt',text)
  other,_=self.user(1)
  with self.assertRaises(api.APIError):other.call('school-exams/attempts/'+e['attemptId'])
 def test_advanced_school_stays_grade_five_and_vip_guarded(self):
  for grade in(1,2,3,4):
   c,_=self.user(grade,'VIP+')
   with self.assertRaises(api.APIError)as error:c.call('school-exams/bank-start',{'school':'cau-giay','requestKey':secrets.token_hex(12)})
   self.assertEqual(error.exception.status,403)
 def test_wallet_preview_no_debit_and_stale_or_changed_criteria_rejected(self):
  c,s=self.user(tier='VIP+')
  with api.connect(self.path,True)as db:
   for kind in('question_advanced','question_thinking','exam_general','exam_school'):ledger.grant(db,s['student_id'],kind,'cards-'+kind+secrets.token_hex(8),20,'2020-01-01T00:00:00Z')
  for kind,count in(('question_advanced',3),('question_thinking',5),('exam_general',10)):
   body={'kind':kind,'count':count};q=c.call('practice-wallet-quote',{'target':'practice-exports','criteria':body})['quote']
   self.assertEqual(q['quantity'],1 if kind=='exam_general'else count);self.assertEqual(q['remaining'],q['balance']-q['quantity'])
   with api.connect(self.path,True)as db:
    self.assertFalse(db.execute('SELECT 1 FROM entitlement_spends_v1 WHERE student_id=?',(s['student_id'],)).fetchone())
    check(db,s,'practice-exports',body,q)
    with self.assertRaises(api.APIError):check(db,s,'practice-exports',{**body,'topic':'different'},q)
    ledger.spend(db,s['student_id'],kind,'other-'+secrets.token_hex(8),1,api.stamp())
    with self.assertRaises(api.APIError)as error:check(db,s,'practice-exports',body,q)
    self.assertEqual(error.exception.status,409)
    db.rollback()
 def test_school_preview_real_matrix_count_and_free_sgk(self):
  c,s=self.user(tier='VIP+')
  with api.connect(self.path,True)as db:
   ledger.grant(db,s['student_id'],'exam_school','school-'+secrets.token_hex(8),3,'2020-01-01T00:00:00Z')
   result=quote(db,s,'school-exams/bank-start',{'school':'marie-curie'})
   from backend.cdnc_school import configuration
   bp=next(p for p in configuration()[0]['blueprints']if p['school_code']=='MC')
   self.assertEqual(result['count'],bp['total_questions']);self.assertEqual(result['quantity'],1)
   self.assertEqual(quote(db,s,'practice-exports',{'kind':'sgk','count':10})['quantity'],0)
