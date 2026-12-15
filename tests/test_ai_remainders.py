import json,sqlite3,unittest,io,urllib.error
from unittest.mock import patch
from backend import ai_feedback as ai,ai_runtime as runtime,ai_provider as provider
from backend.ai_problem_remainders import PROBLEM as p,ANSWERS,CANDIDATES

class Remainders(unittest.TestCase):
 def test_all_and_only_answers(self):
  self.assertEqual(ANSWERS,[n for n in range(2001,8000) if (n%7,n%9,n%11)==(3,5,7) and len(set(str(n)))==4])
  self.assertEqual(len(CANDIDATES),9)
  self.assertEqual(sum(r['points'] for r in p['rubric']),10)
 def test_fixture_is_shared_without_accepting_arbitrary_submission(self):
  db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row;db.executescript(ai.SCHEMA+runtime.SCHEMA)
  try:
   a=ai.create(db,1,2,{'problemKey':p['key'],'requestKey':'shared-test-01','mode':'typed','text':p['sample']})
   self.assertEqual(a['problem']['grade'],5)
   with self.assertRaises(ai.api.APIError):runtime.validate_create({'mode':'typed','text':'other input'},p)
   self.assertEqual(runtime.variants(p),p['samples'])
  finally:db.close()
 def test_numeric_points_and_evidence(self):
  lines=p['sample'].splitlines()
  value={'summary':'Bài đúng','criteria':[{'status':'correct','comment':'Đúng','evidence':[{'line':i,'quote':lines[i-1]}]} for i in (1,2,4,6,8)]}
  def send(payload):return {'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(value)}]}],'usage':{'input_tokens':100,'output_tokens':50}}
  r=provider.grade(p,p['sample'],send);self.assertEqual(r['score'],10)
  value['criteria'][-1]['status']='incorrect'
  self.assertEqual(provider.grade(p,p['sample'],send)['score'],8)
 def test_no_mock_certification_for_reasoning_question(self):
  r=ai.mock_feedback(p,p['sample']);self.assertIsNone(r['score'])
  self.assertEqual(r['status'],'needs_review')
 def test_quota_is_classified_without_echoing_provider_body(self):
  error=urllib.error.HTTPError('https://api.openai.com/v1/responses',429,'',{},io.BytesIO(b'{"error":{"code":"credit_balance_exhausted","type":"insufficient_quota","message":"private request data"}}'))
  with patch.object(provider,'key',return_value='not-a-real-key'),patch('urllib.request.OpenerDirector.open',side_effect=error):
   with self.assertRaises(provider.ProviderError) as caught:provider.transport({})
  self.assertEqual(caught.exception.code,'api_quota_exhausted')
  self.assertNotIn('private request data',str(caught.exception))
 def test_quota_failure_leaves_draft_and_never_retries(self):
  db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row;db.executescript(ai.SCHEMA+runtime.SCHEMA)
  try:
   a=ai.create(db,1,5,{'problemKey':p['key'],'requestKey':'quota-test-01','mode':'typed','text':p['sample']});db.commit()
   calls=[]
   def fail():calls.append(1);raise provider.ProviderError(code='api_quota_exhausted')
   with self.assertRaises(ai.api.APIError) as caught:runtime.call(db,ai.owned(db,1,a['id']),'grade',b'synthetic',fail)
   self.assertEqual(caught.exception.code,'ai_api_quota_exhausted');self.assertIn('chưa có điểm AI',str(caught.exception))
   with self.assertRaises(ai.api.APIError):runtime.call(db,ai.owned(db,1,a['id']),'grade',b'synthetic',fail)
   self.assertEqual(calls,[1]);self.assertIsNone(ai.owned(db,1,a['id'])['result'])
  finally:db.close()
