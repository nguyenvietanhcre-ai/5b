import json
import tempfile
import threading
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import weekly_reports as w
from backend import weekly_reports_mail as mail
from backend.platform_api import APIError

def result():
    return {'learned':[{'text':'Con đã hoàn thành các hoạt động được ghi nhận.','evidenceIds':['v1']}],
      'progress':[{'text':'Chưa đủ dữ liệu bài tương đương để so sánh với tuần trước.','evidenceIds':['p1']}],
      'review':[{'text':'Con nên xem lại các bài luyện đã nộp.','evidenceIds':['p1']}],
      'nextSteps':[{'text':'Cùng con ôn lại nội dung vừa học.','activityId':'review'},{'text':'Đọc và sửa lại cách làm trong bài đã nộp.','activityId':'review'}]}

def provider(payload):
    return {'status':'completed','model':w.MODEL,'usage':{'input_tokens':2000,'output_tokens':800},
      'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(result())}]}]}

class WeeklyReportsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'weekly.sqlite3';self.batch=w.prepare(self.path,'2026-11-30')
        self.state=w.state(self.path);self.active=[r for r in self.state['reports'] if r['state']=='draft'];self.sid=self.active[0]['id']

    def test_week_bounds_and_timezone(self):
        vn=timezone(timedelta(hours=7))
        self.assertEqual(w.next_schedule(datetime(2026,12,14,6,59,tzinfo=vn)),'2026-12-14T07:00:00+07:00')
        self.assertEqual(w.next_schedule(datetime(2026,12,14,7,0,tzinfo=vn)),'2026-12-21T07:00:00+07:00')
        self.assertEqual(w.next_schedule(datetime(2026,12,13,23,0,tzinfo=timezone.utc)),'2026-12-14T07:00:00+07:00')
        for value in ['2026-12-15','bad',None,'2025-12-01']:
            with self.assertRaises(APIError):w.week_start(value)

    def test_grouping_free_excluded_and_prepare_idempotent(self):
        self.assertEqual(w.prepare(self.path,'2026-11-30'),self.batch)
        self.assertEqual(len(self.state['reports']),3)
        self.assertEqual(len(self.active),2)
        self.assertEqual({r['family_id'] for r in self.active},{'garden-demo'})
        self.assertNotIn('free',[r['plan'] for r in self.state['reports']])

    def test_payload_has_no_names_emails_or_internal_ids(self):
        payload=w.request_payload(self.active[0]['snapshot']);text=json.dumps(payload,ensure_ascii=False)
        self.assertNotIn(self.active[0]['child_name'],text);self.assertNotIn(self.sid,text);self.assertNotIn('garden-demo',text)
        self.assertEqual(payload['model'],'gpt-6.1-terra');self.assertIs(payload['store'],False)
        self.assertNotIn('tools',payload)
        with self.assertRaises(APIError):w.request_payload({**self.active[0]['snapshot'],'synthetic':False})

    def test_success_accounting_and_cached_replay(self):
        with patch.object(w.ai_provider,'transport',side_effect=provider) as sent,patch.object(w.ai_provider,'ready',return_value=True):
            self.assertFalse(w.generate(self.path,self.sid)['cached'])
            self.assertTrue(w.generate(self.path,self.sid)['cached']);self.assertEqual(sent.call_count,1)
        state=w.state(self.path)
        self.assertEqual(state['budget']['usedAndReservedUSD'],.006)
        self.assertEqual(state['calls'][0]['state'],'done')
        self.assertEqual(next(r for r in state['reports'] if r['id']==self.sid)['state'],'ready')

    def test_unknown_outcome_keeps_reservation_and_never_retries(self):
        with patch.object(w.ai_provider,'transport',side_effect=TimeoutError('secret body must never be logged')) as sent,patch.object(w.ai_provider,'ready',return_value=True):
            with self.assertRaises(APIError) as error:w.generate(self.path,self.sid)
            self.assertNotIn('secret',str(error.exception))
            with self.assertRaises(APIError):w.generate(self.path,self.sid)
            self.assertEqual(sent.call_count,1)
        state=w.state(self.path);self.assertEqual(state['budget']['usedAndReservedUSD'],.05);self.assertEqual(state['calls'][0]['state'],'unknown')

    def test_invalid_paid_response_still_accounts_for_usage(self):
        def invalid(payload):
            raw=provider(payload);raw['output'][0]['content'][0]['text']='{}';return raw
        with self.assertRaises(APIError):w.generate(self.path,self.sid,invalid)
        self.assertEqual(w.state(self.path)['budget']['usedAndReservedUSD'],.006)
        with self.assertRaises(APIError):w.generate(self.path,self.sid,provider)

    def test_budget_includes_reservations_and_hard_stops_before_provider(self):
        w.generate(self.path,self.sid,provider)
        with w.store(self.path) as db:db.execute('UPDATE weekly_calls SET charged_micro=?',(w.LIMIT-w.RESERVE+1,))
        with patch.object(w.ai_provider,'transport') as sent,patch.object(w.ai_provider,'ready',return_value=True):
            with self.assertRaises(APIError) as e:w.generate(self.path,self.active[1]['id'])
            self.assertEqual(e.exception.status,429);sent.assert_not_called()

    def test_monthly_budget_resets_but_report_not_regenerated(self):
        w.generate(self.path,self.sid,provider)
        with w.store(self.path) as db:db.execute("UPDATE weekly_calls SET month='2026-01',charged_micro=?",(w.LIMIT,))
        self.assertEqual(w.state(self.path)['budget']['usedAndReservedUSD'],0)
        self.assertTrue(w.generate(self.path,self.sid,provider)['cached'])
        w.generate(self.path,self.active[1]['id'],provider)

    def test_concurrent_same_report_cannot_double_charge(self):
        entered=threading.Event();release=threading.Event();errors=[]
        def slow(payload):entered.set();release.wait(5);return provider(payload)
        def run():
            try:w.generate(self.path,self.sid,slow)
            except Exception as e:errors.append(e)
        t=threading.Thread(target=run);t.start();self.assertTrue(entered.wait(5))
        try:
            with self.assertRaises(APIError) as e:w.generate(self.path,self.sid,provider)
            self.assertEqual(e.exception.status,409)
        finally:release.set();t.join(5)
        self.assertFalse(errors);self.assertEqual(len(w.state(self.path)['calls']),1)

    def test_no_activity_never_calls_ai(self):
        row=next(r for r in self.state['reports'] if r['state']=='no_activity')
        with patch.object(w.ai_provider,'transport') as sent:
            self.assertEqual(w.generate(self.path,row['id'])['state'],'no_activity');sent.assert_not_called()

    def test_no_key_never_falls_back_to_mock(self):
        with patch.object(w.ai_provider,'ready',return_value=False):
            with self.assertRaises(APIError) as e:w.generate(self.path,self.sid)
        self.assertEqual(e.exception.status,503);self.assertEqual(w.state(self.path)['calls'],[])

    def test_evidence_numbers_links_and_unknown_activities_rejected(self):
        snapshot=self.active[0]['snapshot']
        for key,value in [('text','Con đã học 999 bài.'),('text','<script>alert()</script>'),('evidenceIds',['missing'])]:
            data=result();data['learned'][0][key]=value
            with self.assertRaises(ValueError):w.validate_result(data,snapshot)
        data=result();data['nextSteps'][0]['activityId']='external-link'
        with self.assertRaises(ValueError):w.validate_result(data,snapshot)

    def test_capture_waits_for_all_children_and_is_idempotent(self):
        with self.assertRaises(APIError):w.capture(self.path,self.batch,'garden-demo')
        for row in self.active:w.generate(self.path,row['id'],provider)
        first=w.capture(self.path,self.batch,'garden-demo');again=w.capture(self.path,self.batch,'garden-demo')
        self.assertEqual(first['id'],again['id']);self.assertEqual(first['childCount'],2);self.assertFalse(first['externalSent'])
        self.assertIn('Mầm Xanh',first['html']);self.assertIn('Nắng Nhỏ',first['html']);self.assertNotIn('Bạn Free',first['html'])
        self.assertIn('Reply-To: hotro@5bmath.vn',first['eml']);self.assertEqual(len(w.state(self.path)['emails']),1)
        self.assertEqual(len(w.state(self.path)['calls']),2)

    def test_empty_family_email_truthful_and_escaped(self):
        email=w.capture(self.path,self.batch,'quiet-demo')
        self.assertIn('Chưa đủ dữ liệu',email['html']);self.assertEqual(w.state(self.path)['calls'],[])
        with w.store(self.path) as db:db.execute("UPDATE weekly_reports SET child_name='<script>alert(1)</script>' WHERE family_id='quiet-demo'")
        email=w.capture(self.path,self.batch,'quiet-demo')
        self.assertNotIn('<script>',email['html']);self.assertIn('&lt;script&gt;',email['html'])

    def test_unknown_family_not_captured_and_transport_disabled(self):
        with self.assertRaises(APIError):w.capture(self.path,self.batch,'real-family')
        with self.assertRaises(RuntimeError):mail.send_cloudflare({},'test@example.com')
        with self.assertRaises(ValueError):mail.cloudflare_payload({},'a@example.com\r\nBcc:other@example.com')

    def test_dispatch_admin_auth_and_csrf(self):
        handler=SimpleNamespace(server=SimpleNamespace(database_path=self.path),headers={'Host':'localhost','Origin':'http://localhost'},path=w.PREFIX)
        from contextlib import nullcontext
        with patch.object(w.api,'connect',return_value=nullcontext(None)),patch('backend.staff_api.read_session',return_value=None):
            with self.assertRaises(APIError) as e:w.dispatch(handler,'GET',w.PREFIX,{})
            self.assertEqual(e.exception.status,401)
        with patch.object(w.api,'connect',return_value=nullcontext(None)),patch('backend.staff_api.read_session',return_value={'role':'teacher'}):
            with self.assertRaises(APIError) as e:w.dispatch(handler,'GET',w.PREFIX,{})
            self.assertEqual(e.exception.status,403)
        with patch.object(w.api,'connect',return_value=nullcontext(None)),patch('backend.staff_api.read_session',return_value={'role':'admin','csrf_token':'valid'}):
            with self.assertRaises(APIError) as e:w.dispatch(handler,'POST',w.PREFIX+'/prepare',{'week':'2026-11-30'})
            self.assertEqual(e.exception.status,403)

if __name__=='__main__':unittest.main()
