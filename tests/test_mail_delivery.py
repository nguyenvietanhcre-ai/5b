"""Transactional mail using isolated families and a deterministic fake provider."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import platform_api as api, mail_delivery as mail, mail_reports as reports, family_google as google, mail_webhook
from backend.database import initialize
from backend.arena import Arena
from backend.staff_api import create_first_admin
from backend.website_legal import VERSION
from test_family_referrals_v4 import FamilyClient

AT = datetime(2026, 12, 13, 6, 45, tzinfo=mail.VN)


class Provider(mail.Local):
    def __init__(self, used=0, monthly=0, fail=None):
        self.used, self.monthly, self.fail, self.sent = used, monthly, fail, []
    def usage(self, at):
        data = super().usage(at)
        data['daily']['used'] = self.used
        data['monthly']['used'] = self.monthly
        return data
    def send(self, payload, event):
        if self.fail:
            raise self.fail
        self.sent.append((payload, event))
        return 'provider-' + event


class MailTests(unittest.TestCase):
    def setUp(self):
        root = Path('/qa/test-databases') if Path('/qa').exists() else Path(__file__).resolve().parents[2] / 'test-databases'
        root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'mail.sqlite3'; initialize(self.path); api.initialize_catalog(self.path)
        self.server = SimpleNamespace(database_path=self.path, review_upgrades=False, arena=Arena())
        for patcher in (patch.object(api, 'ITERATIONS', 1000), patch.object(api, 'now', return_value=AT),
                        patch.dict(os.environ, {'MAM_TOAN_MAIL_PROVIDER': 'resend', 'MAM_TOAN_RESEND_API_KEY': 'fake-isolated-test-key', 'MAM_TOAN_RESET_BASE_URL': 'http://localhost:8765'})):
            patcher.start(); self.addCleanup(patcher.stop)
        self.admin = {'id': create_first_admin(self.path, 'test-admin', 'QA', 'test-password'), 'role': 'admin'}
        self.client = FamilyClient(self.server)
        self.email = secrets.token_hex(8) + '@example.test'
        result = self.client.call('register', {'email': self.email, 'password': 'test-parent-password', 'requestKey': secrets.token_hex(16),
            'legalConsent': {'accepted': True, 'version': VERSION, 'name': 'Ba mẹ QA', 'contact': self.email, 'role': 'parent'}})
        self.fid = result['family']['id']

    def count(self, sql, params=()):
        with api.connect(self.path) as db:
            return db.execute(sql, params).fetchone()[0]

    def enqueue(self):
        with api.connect(self.path, True) as db:
            mail.enqueue_reset(db, db.execute('SELECT * FROM family_accounts WHERE id=?', (self.fid,)).fetchone(), AT)

    def children(self):
        self.client.call('parent/unlock', {'password': 'test-parent-password'})
        ids = []
        for index in range(2):
            result = self.client.call('children/add', {'requestKey': secrets.token_hex(16), 'name': 'Con QA ' + str(index+1), 'grade': 5, 'birthYear': api.academic()[0]-10, 'mascot': 'sprout', 'pin': '4321',
                'legalConsent': {'accepted': True, 'version': VERSION, 'name': 'Ba mẹ QA', 'contact': self.email, 'role': 'parent'}})
        ids = [c['id'] for c in result['children']]
        with api.connect(self.path, True) as db:
            for sid in ids:
                aid = db.execute('SELECT account_id FROM students WHERE id=?', (sid,)).fetchone()[0]
                db.execute('UPDATE accounts SET vip_plus_expires_at=? WHERE id=?', (api.stamp(AT+timedelta(days=30)), aid))
            db.execute('INSERT INTO mail_recipients VALUES(?,?,?,?,?)', (self.fid, self.email, 1, mail.stamp(AT), self.admin['id']))
            db.execute('UPDATE mail_settings SET reports_enabled=1 WHERE id=1')
        return ids

    def test_registration_sends_zero_mail(self):
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'), 0)

    def test_reset_token_only_hash_in_db_one_use_and_preserve_sessions(self):
        self.client.call('password/reset/request', {'email': self.email})
        p = Provider(); self.assertTrue(mail.run_once(self.path, AT, p))
        token = p.sent[0][0]['text'].split('#token=')[1]
        with api.connect(self.path) as db:
            job = dict(db.execute('SELECT * FROM mail_outbox').fetchone())
            self.assertNotIn(token, json.dumps(job))
            self.assertEqual(job['state'], 'accepted')
        old_cookie = self.client.headers['Cookie']
        reset = self.client.call('password/reset/confirm', {'token': token, 'newPassword': 'new-test-password', 'confirmPassword': 'new-test-password'})
        self.assertTrue(reset['authenticated'])
        self.assertEqual(reset['scope'], 'parent_full')
        self.assertNotEqual(self.client.headers['Cookie'], old_cookie)
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 2)
        with self.assertRaises(api.APIError):
            self.client.call('password/reset/confirm', {'token': token, 'newPassword': 'new-test-password', 'confirmPassword': 'new-test-password'})
        self.assertTrue(self.client.call('state')['authenticated'])

    def test_quota_reset_delays_minting_until_actual_send(self):
        self.enqueue(); p = Provider(used=100)
        self.assertFalse(mail.run_once(self.path, AT, p))
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets'), 0)
        later = AT.replace(hour=7, minute=1)
        p.used = 0; self.assertTrue(mail.run_once(self.path, later, p))
        self.assertEqual(self.count('SELECT expires_at FROM family_password_resets'), api.stamp(later+timedelta(minutes=20)))

    def test_stale_usage_cannot_reuse_last_slot(self):
        self.enqueue(); self.enqueue(); p = Provider(used=99)
        self.assertTrue(mail.run_once(self.path, AT, p))
        self.assertFalse(mail.run_once(self.path, AT, p))
        self.assertEqual(len(p.sent), 1)

    def test_monthly_cap_prevents_send_after_daily_reset(self):
        self.enqueue(); p = Provider(monthly=3000)
        self.assertFalse(mail.run_once(self.path, AT.replace(hour=7), p))
        self.assertEqual(p.sent, [])

    def test_unknown_never_automatically_resends(self):
        self.enqueue(); p = Provider(fail=TimeoutError())
        self.assertTrue(mail.run_once(self.path, AT, p))
        self.assertEqual(self.count('SELECT state FROM mail_outbox'), 'unknown')
        self.assertFalse(mail.run_once(self.path, AT+timedelta(minutes=3), p))

    def test_rejected_quota_preserves_job_and_does_not_charge_local_slot(self):
        self.enqueue(); p = Provider(fail=mail.Rejected('daily_quota_exceeded'))
        self.assertTrue(mail.run_once(self.path, AT, p))
        self.assertEqual(self.count('SELECT state FROM mail_outbox'), 'queued')
        self.assertEqual(self.count('SELECT counted FROM mail_attempts'), 0)
        self.assertFalse(mail.run_once(self.path, AT, p))

    def test_process_lease_prevents_two_simultaneous_claims(self):
        self.enqueue(); self.enqueue(); p = Provider(used=99)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: mail.run_once(self.path, AT, p), range(2)))
        self.assertEqual(len(p.sent), 1)

    def test_report_grouping_priority_window_and_approval_idempotency(self):
        ids = self.children()
        rid = reports.prepare(self.path, self.fid, '2026-12-06', at=AT)
        self.assertEqual(rid, reports.prepare(self.path, self.fid, '2026-12-06', at=AT))
        with api.connect(self.path, True) as db:
            first = reports.approve(db, rid, self.admin, 'Nhận xét thử', AT)
            self.assertEqual(first, reports.approve(db, rid, self.admin, 'Không được đổi', AT))
        self.enqueue(); p = Provider()
        self.assertTrue(mail.run_once(self.path, AT.replace(hour=12), p))
        self.assertIn('Đặt lại', p.sent[0][0]['subject'])
        self.assertFalse(mail.run_once(self.path, AT.replace(hour=12), p))
        self.assertTrue(mail.run_once(self.path, AT, p))
        self.assertEqual(p.sent[1][0]['to'], [self.email])
        self.assertIn('Con QA 1', p.sent[1][0]['text']); self.assertIn('Con QA 2', p.sent[1][0]['text'])
        self.assertNotIn('Không được đổi', p.sent[1][0]['text'])

    def test_report_cancelled_when_parent_email_or_membership_changes(self):
        self.children(); rid = reports.prepare(self.path, self.fid, '2026-12-06', at=AT)
        with api.connect(self.path, True) as db:
            reports.approve(db, rid, self.admin, '', AT)
            db.execute('UPDATE family_accounts SET email=? WHERE id=?', ('changed@example.test', self.fid))
        p = Provider(); mail.run_once(self.path, AT, p)
        self.assertEqual(p.sent, [])
        self.assertEqual(self.count('SELECT error FROM mail_outbox'), 'report_not_eligible')

    def test_week_snapshot_includes_more_than_200_and_excludes_later_attempts(self):
        ids = self.children()
        with api.connect(self.path, True) as db:
            for index in range(420):
                when = '2026-12-08T10:00:00+00:00' if index < 210 else '2026-12-14T10:00:00+00:00'
                due = when.replace('10:00', '10:30')
                eid = db.execute('INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status) VALUES(?,?,5,30,\'published\')', ('mail-bound-'+str(index), 'Bài QA '+str(index))).lastrowid
                db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,submitted_at,earned_points,total_points,status) VALUES(?,?,?,?,?,1,1,'submitted')", (eid, ids[0], when, due, when))
        rid = reports.prepare(self.path, self.fid, '2026-12-06', at=AT)
        with api.connect(self.path) as db:
            snapshot = json.loads(db.execute('SELECT snapshot_json FROM mail_reports WHERE id=?', (rid,)).fetchone()[0])
            from backend.learning_insights import progress_entries
            legacy_view = progress_entries(SimpleNamespace(server=self.server), db, ids[0])
            self.assertEqual(len(legacy_view), 200)
        entries = snapshot['children'][0]['exercises']
        self.assertEqual(len(entries), 210)
        self.assertTrue(all(row['finishedAt'].startswith('2026-12-08') for row in entries))

    def test_signature_raw_bytes_replay_and_tamper(self):
        key = b'isolated-webhook-test-key'; secret = 'whsec_'+base64.b64encode(key).decode()
        raw = b'{"type":"email.delivered","data":{"email_id":"x"}}'
        ts = str(int(AT.timestamp())); identity = 'test_event'
        signature = base64.b64encode(hmac.new(key, (identity+'.'+ts+'.').encode()+raw, hashlib.sha256).digest()).decode()
        headers = {'svix-id': identity, 'svix-timestamp': ts, 'svix-signature': 'v1,'+signature}
        with patch.dict(os.environ, {'MAM_TOAN_RESEND_WEBHOOK_SECRET': secret}):
            eid, event = mail_webhook.verify(raw, headers, AT)
            with api.connect(self.path, True) as db:
                mail_webhook.apply(db, eid, event); mail_webhook.apply(db, eid, event)
            with self.assertRaises(api.APIError):
                mail_webhook.verify(raw+b' ', headers, AT)
        self.assertEqual(self.count('SELECT count(*) FROM mail_events'), 1)

    def test_delivery_event_before_send_receipt_is_reconciled(self):
        self.enqueue()
        with api.connect(self.path, True) as db:
            event = db.execute('SELECT event_key FROM mail_outbox').fetchone()[0]
            mail_webhook.apply(db, 'early-event', {'type': 'email.delivered', 'data': {'email_id': 'provider-'+event}})
        mail.run_once(self.path, AT, Provider())
        self.assertEqual(self.count('SELECT state FROM mail_outbox'), 'delivered')

    def test_missing_admin_session_and_csrf_deny_email_management(self):
        from backend import mail_admin, staff_api
        with patch.object(staff_api, 'read_session', return_value=None), self.assertRaises(api.APIError) as caught:
            mail_admin.dispatch(self.client, 'GET', '/api/staff/email', {})
        self.assertEqual(caught.exception.status, 401)
        user = {**self.admin, 'csrf_token': 'admin-csrf-test'}
        with patch.object(staff_api, 'read_session', return_value=user), self.assertRaises(api.APIError) as caught:
            mail_admin.dispatch(self.client, 'POST', '/api/staff/email/settings', {'reportsEnabled': True})
        self.assertEqual(caught.exception.status, 403)

    def test_google_state_cookie_code_bound_no_email_auto_link(self):
        cfg = {'client_id': 'test.apps.googleusercontent.com', 'client_secret': 'synthetic-client-secret', 'redirect_uris': ['http://localhost:8765'+google.CALLBACK]}
        with patch.object(google, 'credentials', return_value=cfg), patch.object(google, 'google_identity', return_value={'sub': 'subject-test', 'email': self.email, 'name': 'QA'}):
            begin = google.start(self.client, {'acceptedTerms': True, 'legalVersion': VERSION})
            from urllib.parse import urlsplit, parse_qs
            query = parse_qs(urlsplit(begin['url']).query)
            self.assertIn('code_challenge', query)
            self.client.headers['Cookie'] = self.client.api_headers['Set-Cookie'].split(';')[0]
            self.assertEqual(google.complete(self.client, {'state': query['state'], 'code': ['fake-code']}), 'existing')
            self.assertEqual(google.complete(self.client, {'state': query['state'], 'code': ['fake-code']}), 'failed')
        self.assertEqual(self.count('SELECT count(*) FROM family_google_identities'), 0)

    def test_google_new_account_requires_matching_cookie_and_creates_no_mail(self):
        cfg = {'client_id': 'test.apps.googleusercontent.com', 'client_secret': 'synthetic-client-secret', 'redirect_uris': ['http://localhost:8765'+google.CALLBACK]}
        with patch.object(google, 'credentials', return_value=cfg), patch.object(google, 'google_identity', return_value={'sub': 'new-subject', 'email': 'google-qa@example.test', 'name': 'Ba mẹ Google'}):
            begin = google.start(self.client, {'acceptedTerms': True, 'legalVersion': VERSION})
            from urllib.parse import urlsplit, parse_qs
            query = parse_qs(urlsplit(begin['url']).query); body = {'state': query['state'], 'code': ['fake-code']}
            cookie = self.client.api_headers['Set-Cookie'].split(';')[0]
            self.assertEqual(google.complete(self.client, body), 'failed')
            self.client.headers['Cookie'] = cookie
            self.assertIsNone(google.complete(self.client, body))
            self.assertIn('family', self.client.api_headers['Set-Cookie'])
        self.assertEqual(self.count('SELECT count(*) FROM family_google_identities'), 1)
        self.assertEqual(self.count('SELECT count(*) FROM family_signup_trials_v1'), 2)
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'), 0)


if __name__ == '__main__':
    unittest.main()
