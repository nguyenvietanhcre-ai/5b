"""Password recovery issues a new parent session, using isolated issued tokens."""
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
from urllib.parse import parse_qs, urlsplit

from backend import family_accounts as family, family_google as google
from backend import mail_delivery as mail, platform_api as api
from backend.arena import Arena
from backend.database import initialize
from backend.website_legal import VERSION
from test_family_referrals_v4 import FamilyClient


AT = datetime(2026, 12, 13, 6, 45, tzinfo=mail.VN)
OLD_PASSWORD = 'isolated-reset-old-42'
NEW_PASSWORD = 'isolated-reset-new-73'


class CapturingTransport(mail.Local):
    """Records payloads without opening any network connection."""
    def __init__(self, used=0):
        self.used, self.sent = used, []

    def usage(self, at):
        result = super().usage(at)
        result['daily']['used'] = self.used
        return result

    def send(self, payload, event):
        self.sent.append(payload)
        return 'synthetic-reset-provider-' + event


class PasswordResetAutologinTests(unittest.TestCase):
    def setUp(self):
        root = Path('/qa/test-databases') if Path('/qa').exists() else Path(__file__).resolve().parents[2] / 'test-databases'
        root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'reset-autologin.sqlite3'
        initialize(self.path)
        api.initialize_catalog(self.path)
        self.server = SimpleNamespace(database_path=self.path, review_upgrades=False, arena=Arena())
        real_instant = mail.instant
        for patcher in (
            patch.object(api, 'ITERATIONS', 1000),
            patch.object(api, 'now', return_value=AT),
            patch.object(mail, 'instant', side_effect=lambda value=None: real_instant(value if value is not None else AT)),
            patch.dict(os.environ, {
                'MAM_TOAN_MAIL_PROVIDER': 'resend',
                'MAM_TOAN_RESEND_API_KEY': 'synthetic-reset-autologin-test-key',
                'MAM_TOAN_RESET_BASE_URL': 'http://localhost:8765',
                'MAM_TOAN_MAIL_TOKEN_KEY_FILE': str(Path(self.temp.name) / 'mail-token.key'),
            }),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def rows(self, sql, params=()):
        with api.connect(self.path) as db:
            return [tuple(row) for row in db.execute(sql, params)]

    def count(self, sql, params=()):
        return self.rows(sql, params)[0][0]

    def parent(self, children=0):
        client = FamilyClient(self.server)
        email = secrets.token_hex(8) + '@example.test'
        state = client.call('register', {
            'email': email, 'password': OLD_PASSWORD, 'requestKey': secrets.token_hex(16),
            'legalConsent': {'accepted': True, 'version': VERSION, 'name': 'Ba mẹ reset QA', 'contact': email, 'role': 'parent'},
        })
        state = client.call('parent/unlock', {'password': OLD_PASSWORD})
        for index in range(children):
            state = client.call('children/add', {
                'name': 'Con reset QA ' + str(index + 1), 'age': 10, 'requestKey': secrets.token_hex(16),
            })
        return client, state, email

    def other_device(self, email):
        client = FamilyClient(self.server)
        client.call('login', {'email': email, 'password': OLD_PASSWORD})
        return client

    def request_reset(self, email, client=None):
        return (client or FamilyClient(self.server)).call('password/reset/request', {'email': email})

    def issue_reset(self, email):
        self.request_reset(email)
        transport = CapturingTransport()
        self.assertTrue(mail.run_once(self.path, AT, transport))
        self.assertEqual(len(transport.sent), 1)
        return transport.sent[0]['text'].split('#token=')[1]

    def confirm(self, client, token, password=NEW_PASSWORD):
        return client.call('password/reset/confirm', {
            'token': token, 'newPassword': password, 'confirmPassword': password,
        })

    def assert_denied(self, action, status=400):
        with self.assertRaises(api.APIError) as caught:
            action()
        self.assertEqual(caught.exception.status, status)

    def assert_new_parent(self, client, state, fid):
        self.assertTrue(state['ok'])
        self.assertTrue(state['authenticated'])
        self.assertEqual(state['family']['id'], fid)
        self.assertEqual(state['scope'], 'parent_full')
        self.assertEqual(state['activeProfile'], {'type': 'parent', 'childId': None})
        self.assertIsNone(state['selectedChildId'])
        self.assertFalse(state['parentLocked'])
        self.assertFalse(state['onboarding']['needsPassword'])
        self.assertFalse(state['device']['childOnly'])
        self.assertTrue(state['csrf'])
        self.assertTrue(state['context'])
        self.assertTrue(client.headers.get('Cookie', '').startswith(family.COOKIE + '='))
        with api.connect(self.path) as db:
            row = family._row(client, db)
            self.assertIsNotNone(row)
            self.assertEqual(row['family_id'], fid)
            self.assertEqual(row['parent_password_verified'], 1)
            self.assertIsNone(row['allowed_student_id'])
            self.assertFalse(family._parent_expired(row))

    def test_confirm_creates_new_parent_and_preserves_previous_family_devices(self):
        original, initial, email = self.parent(children=2)
        other = self.other_device(email)
        fid = initial['family']['id']
        old_ids = set(self.rows('SELECT id FROM family_devices WHERE family_id=?', (fid,)))
        token = self.issue_reset(email)
        self.request_reset(email)
        recovery = FamilyClient(self.server)
        state = self.confirm(recovery, token)
        self.assert_new_parent(recovery, state, fid)
        self.assertEqual({child['id'] for child in state['children']}, {child['id'] for child in initial['children']})
        self.assertTrue(original.call('state')['authenticated'])
        self.assertTrue(other.call('state')['authenticated'])
        active = set(self.rows('SELECT id FROM family_devices WHERE family_id=? AND revoked_at IS NULL', (fid,)))
        self.assertEqual(len(active), len(old_ids) + 1)
        self.assertTrue(old_ids < active)
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets WHERE redeemed_at IS NULL'), 0)
        self.assertEqual(self.count("SELECT count(*) FROM mail_outbox WHERE state='queued'"), 0)
        self.assertEqual(self.count("SELECT count(*) FROM mail_outbox WHERE state='cancelled' AND error='password_changed'"), 1)

    def test_existing_other_family_child_cookie_cannot_change_recovery_identity(self):
        _, target, target_email = self.parent(children=1)
        browser, foreign, _ = self.parent(children=1)
        foreign_id = foreign['children'][0]['id']
        browser.call('select', {'childId': foreign_id})
        token = self.issue_reset(target_email)
        state = self.confirm(browser, token)
        self.assert_new_parent(browser, state, target['family']['id'])
        self.assertEqual({child['id'] for child in state['children']}, {child['id'] for child in target['children']})
        self.assertNotIn(foreign_id, {child['id'] for child in state['children']})

    def test_reset_from_child_only_device_creates_unrestricted_parent_session(self):
        browser, initial, email = self.parent(children=1)
        sid = initial['children'][0]['id']
        restricted = browser.call('devices/configure', {'childOnly': True, 'childId': sid})
        self.assertTrue(restricted['device']['childOnly'])
        token = self.issue_reset(email)
        state = self.confirm(browser, token)
        self.assert_new_parent(browser, state, initial['family']['id'])

    def test_replayed_token_does_not_replace_or_revoke_new_session(self):
        _, initial, email = self.parent()
        token = self.issue_reset(email)
        recovery = FamilyClient(self.server)
        self.assert_new_parent(recovery, self.confirm(recovery, token), initial['family']['id'])
        cookie, csrf, context = recovery.headers['Cookie'], recovery.csrf, recovery.context
        self.assert_denied(lambda: self.confirm(recovery, token, OLD_PASSWORD))
        self.assertEqual(recovery.headers['Cookie'], cookie)
        state = recovery.call('state')
        self.assertTrue(state['authenticated'])
        self.assertEqual(state['csrf'], csrf)
        self.assertEqual(state['context'], context)
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 2)

    def test_expired_token_keeps_existing_credentials_and_sessions(self):
        original, initial, email = self.parent()
        other = self.other_device(email)
        token = self.issue_reset(email)
        before = self.rows('SELECT password_hash,auth_revision FROM family_accounts WHERE id=?', (initial['family']['id'],))
        with patch.object(api, 'now', return_value=AT + timedelta(minutes=21)):
            self.assert_denied(lambda: self.confirm(FamilyClient(self.server), token))
        self.assertEqual(self.rows('SELECT password_hash,auth_revision FROM family_accounts WHERE id=?', (initial['family']['id'],)), before)
        self.assertTrue(original.call('state')['authenticated'])
        self.assertTrue(other.call('state')['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 2)
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets WHERE redeemed_at IS NULL'), 1)

    def test_mismatched_confirmation_keeps_token_and_existing_sessions_until_valid_retry(self):
        original, initial, email = self.parent()
        other = self.other_device(email)
        token = self.issue_reset(email)
        before = self.rows('SELECT password_hash,auth_revision FROM family_accounts WHERE id=?', (initial['family']['id'],))
        recovery = FamilyClient(self.server)
        self.assert_denied(lambda: recovery.call('password/reset/confirm', {
            'token': token, 'newPassword': NEW_PASSWORD, 'confirmPassword': OLD_PASSWORD,
        }))
        self.assertEqual(self.rows('SELECT password_hash,auth_revision FROM family_accounts WHERE id=?', (initial['family']['id'],)), before)
        self.assertTrue(original.call('state')['authenticated'])
        self.assertTrue(other.call('state')['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets WHERE redeemed_at IS NULL'), 1)
        self.assert_new_parent(recovery, self.confirm(recovery, token), initial['family']['id'])

    def test_racing_confirmations_have_one_winner_and_one_new_parent_session(self):
        original, initial, email = self.parent()
        token = self.issue_reset(email)
        barrier = threading.Barrier(2)

        def attempt(index):
            client = FamilyClient(self.server)
            password = NEW_PASSWORD + '-' + str(index)
            barrier.wait(timeout=10)
            try:
                return client, password, self.confirm(client, token, password), None
            except api.APIError as error:
                return client, password, None, error.status

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(attempt, (1, 2)))
        winners = [row for row in results if row[2] is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual([row[3] for row in results if row[2] is None], [400])
        winner, password, state, _ = winners[0]
        self.assert_new_parent(winner, state, initial['family']['id'])
        self.assertTrue(original.call('state')['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 2)
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets WHERE redeemed_at IS NOT NULL'), 1)
        login = FamilyClient(self.server).call('login', {'email': email, 'password': password})
        self.assertTrue(login['authenticated'])

    def test_session_creation_failure_rolls_back_password_token_and_device_changes(self):
        original, initial, email = self.parent()
        other = self.other_device(email)
        token = self.issue_reset(email)
        self.request_reset(email)
        fid = initial['family']['id']
        credential = self.rows('SELECT password_hash,auth_revision FROM family_accounts WHERE id=?', (fid,))
        devices = self.rows('SELECT id,token_hash,revoked_at,auth_revision FROM family_devices ORDER BY id')
        resets = self.rows('SELECT token_hash,redeemed_at FROM family_password_resets ORDER BY token_hash')
        jobs = self.rows('SELECT id,state,error FROM mail_outbox ORDER BY id')
        real_new_device = family._new_device

        def fail_after_insert(*args, **kwargs):
            real_new_device(*args, **kwargs)
            raise RuntimeError('synthetic session creation failure')

        recovery = FamilyClient(self.server)
        with patch.object(family, '_new_device', side_effect=fail_after_insert), self.assertRaises(RuntimeError):
            self.confirm(recovery, token)
        self.assertEqual(self.rows('SELECT password_hash,auth_revision FROM family_accounts WHERE id=?', (fid,)), credential)
        self.assertEqual(self.rows('SELECT id,token_hash,revoked_at,auth_revision FROM family_devices ORDER BY id'), devices)
        self.assertEqual(self.rows('SELECT token_hash,redeemed_at FROM family_password_resets ORDER BY token_hash'), resets)
        self.assertEqual(self.rows('SELECT id,state,error FROM mail_outbox ORDER BY id'), jobs)
        self.assertTrue(original.call('state')['authenticated'])
        self.assertTrue(other.call('state')['authenticated'])
        self.assert_new_parent(recovery, self.confirm(recovery, token), fid)

    def test_request_message_is_short_and_identical_for_existing_and_unknown_email(self):
        _, _, email = self.parent()
        existing = self.request_reset(email)
        unknown = self.request_reset('unknown-reset-' + secrets.token_hex(6) + '@example.test')
        self.assertEqual(existing, {'ok': True, 'message': 'Vui lòng kiểm tra hộp thư.'})
        self.assertEqual(unknown, existing)
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'), 1)
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets'), 0)

    def test_short_request_message_does_not_claim_delivery_when_quota_is_full(self):
        _, _, email = self.parent()
        result = self.request_reset(email)
        transport = CapturingTransport(used=100)
        self.assertFalse(mail.run_once(self.path, AT, transport))
        self.assertEqual(result['message'], 'Vui lòng kiểm tra hộp thư.')
        self.assertEqual(transport.sent, [])
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets'), 0)
        self.assertEqual(self.count("SELECT count(*) FROM mail_outbox WHERE state='queued'"), 1)

    def test_empty_family_recovery_can_open_parent_overview_without_child_or_password_setup(self):
        _, initial, email = self.parent()
        token = self.issue_reset(email)
        recovery = FamilyClient(self.server)
        state = self.confirm(recovery, token)
        self.assert_new_parent(recovery, state, initial['family']['id'])
        self.assertTrue(state['onboarding']['needsChild'])
        self.assertEqual(state['children'], [])
        overview = recovery.call('parent/overview')
        self.assertTrue(overview['authenticated'])
        self.assertEqual(overview['scope'], 'parent_full')

    def test_google_only_family_recovery_sets_password_and_enters_parent(self):
        browser = FamilyClient(self.server)
        identity = {'sub': 'reset-subject-' + secrets.token_hex(8), 'email': secrets.token_hex(8) + '@example.test', 'name': 'Ba mẹ Google reset QA'}
        cfg = {'client_id': 'synthetic.apps.googleusercontent.com', 'client_secret': 'synthetic-client-secret',
               'redirect_uris': ['http://localhost:8765' + google.CALLBACK]}
        with patch.object(google, 'credentials', return_value=cfg), patch.object(google, 'google_identity', return_value=identity):
            begin = browser.call('google/start', {'acceptedTerms': True, 'legalVersion': VERSION})
            query = parse_qs(urlsplit(begin['url']).query)
            self.assertIsNone(google.complete(browser, {'state': query['state'], 'code': ['synthetic-code']}))
            browser.headers['Cookie'] = browser.api_headers.pop('Set-Cookie').split(';')[0]
        initial = browser.call('state')
        self.assertTrue(initial['onboarding']['needsPassword'])
        token = self.issue_reset(identity['email'])
        recovery = FamilyClient(self.server)
        self.assert_new_parent(recovery, self.confirm(recovery, token), initial['family']['id'])
        self.assertTrue(browser.call('state')['authenticated'])
        self.assertTrue(FamilyClient(self.server).call('login', {'email': identity['email'], 'password': NEW_PASSWORD})['authenticated'])

    def test_recovery_keeps_child_and_parent_capabilities_and_session_tokens_unchanged(self):
        parent, initial, email = self.parent(children=1)
        child = self.other_device(email)
        child.call('parent/unlock', {'password': OLD_PASSWORD})
        child.call('devices/configure', {'childOnly': True, 'childId': initial['children'][0]['id']})
        child.call('select', {'childId': initial['children'][0]['id']})
        def capabilities():
            return self.rows('SELECT id,token_hash,csrf_token,context,scope,selected_student_id,'
                             'allowed_student_id,active_profile,expires_at,parent_password_verified '
                             'FROM family_devices ORDER BY id')
        before = capabilities()
        cookie, context, csrf = child.headers['Cookie'], child.context, child.csrf
        token = self.issue_reset(email)
        self.confirm(FamilyClient(self.server), token)
        self.assertTrue(set(before).issubset(set(capabilities())))
        state = child.call('state')
        self.assertTrue(state['authenticated'])
        self.assertEqual(state['scope'], 'child')
        self.assertTrue(state['device']['childOnly'])
        self.assertEqual((child.headers['Cookie'], child.context, child.csrf), (cookie, context, csrf))
        self.assert_denied(lambda: child.call('parent/unlock', {'password': NEW_PASSWORD}), status=403)
        self.assertEqual(parent.call('state')['scope'], 'parent_full')
        self.assert_denied(lambda: FamilyClient(self.server).call('login', {'email': email, 'password': OLD_PASSWORD}), status=401)
        self.assertTrue(FamilyClient(self.server).call('login', {'email': email, 'password': NEW_PASSWORD})['authenticated'])

    def test_change_and_recovery_never_resurrect_revoked_expired_or_stale_devices(self):
        parent, initial, email = self.parent()
        revoked, expired, stale = [self.other_device(email) for _ in range(3)]
        revoked.call('logout', {})
        with api.connect(self.path, True) as db:
            expired_id = family._row(expired, db)['id']
            stale_id = family._row(stale, db)['id']
            db.execute('UPDATE family_devices SET expires_at=? WHERE id=?', (api.stamp(AT-timedelta(seconds=1)), expired_id))
            db.execute('UPDATE family_devices SET auth_revision=auth_revision-1 WHERE id=?', (stale_id,))
        parent.call('password', {'newPassword': NEW_PASSWORD, 'confirmPassword': NEW_PASSWORD})
        self.confirm(FamilyClient(self.server), self.issue_reset(email), OLD_PASSWORD)
        for client in (revoked, expired, stale):
            self.assertFalse(client.call('state')['authenticated'])
        self.assertTrue(parent.call('state')['authenticated'])


if __name__ == '__main__':
    unittest.main()
