"""Provider billing cycles, persistent reservations and definite rejection.

All families/credentials are synthetic fixtures; the fake provider does no I/O.
"""
import json
import unittest
from datetime import timedelta
import test_mail_delivery as fixtures
from backend import platform_api as api, mail_delivery as mail


class BillingProvider(fixtures.Provider):
    def __init__(self, limit=2, fail=None):
        super().__init__(fail=fail)
        self.limit = limit

    def usage(self, at):
        result = super().usage(at)
        result['monthly'] = {'used': 0, 'limit': self.limit, 'resets_at': '2027-01-12T15:30:12.496Z'}
        return result


class MailQuotaCycleTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.MailTests('test_registration_sends_zero_mail')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.path = self.fixture.path

    def test_midmonth_reset_releases_old_cycle_and_stale_usage_cannot_oversend(self):
        # A two-slot synthetic plan exposes the same boundary as 3,000/3,000,
        # without making thousands of repetitive rows part of the regression.
        provider = BillingProvider(limit=2)
        previous = provider.usage(fixtures.AT)
        previous['monthly'] = {'used': 2, 'limit': 2, 'resets_at': '2026-12-12T15:30:12.496Z'}
        with api.connect(self.path, True) as db:
            db.execute('UPDATE mail_settings SET quota_json=? WHERE id=1', (json.dumps(previous),))
            for index in range(2):
                identity = 'old-cycle-' + str(index)
                db.execute("INSERT INTO mail_outbox(id,event_key,kind,family_id,recipient,ref,state,created_at,expires_at,next_at) VALUES(?,?,'report',?,?,?,'accepted',?,?,?)",
                           (identity, identity, self.fixture.fid, self.fixture.email, 'old-snapshot', '2026-12-10T10:00:00+00:00', '2026-12-11T10:00:00+00:00', '2026-12-10T10:00:00+00:00'))
                db.execute("INSERT INTO mail_attempts(outbox_id,started_at,counted,outcome) VALUES(?,?,1,'accepted')", (identity, '2026-12-10T10:00:00+00:00'))
        for _ in range(3):
            self.fixture.enqueue()
        self.assertTrue(mail.run_once(self.path, fixtures.AT, provider))
        self.assertTrue(mail.run_once(self.path, fixtures.AT, provider))
        self.assertFalse(mail.run_once(self.path, fixtures.AT, provider))
        self.assertEqual(len(provider.sent), 2)
        with api.connect(self.path) as db:
            current = json.loads(db.execute('SELECT quota_json FROM mail_settings').fetchone()[0])
        self.assertEqual(current['monthly']['used'], 2)
        self.assertEqual(current['monthly']['resets_at'], '2027-01-12T15:30:12.496Z')

    def test_unknown_reservation_survives_new_sender_with_stale_provider_usage(self):
        self.fixture.enqueue()
        first = BillingProvider(limit=1, fail=TimeoutError())
        self.assertTrue(mail.run_once(self.path, fixtures.AT, first))
        self.fixture.enqueue()
        new_sender = BillingProvider(limit=1)
        self.assertFalse(mail.run_once(self.path, fixtures.AT + timedelta(minutes=3), new_sender))
        self.assertEqual(new_sender.sent, [])
        self.assertEqual(self.fixture.count("SELECT count(*)FROM mail_outbox WHERE state='unknown'"), 1)

    def test_definite_rate_rejection_returns_reservation_for_other_queued_reset(self):
        self.fixture.enqueue()
        rejected = BillingProvider(limit=1, fail=mail.Rejected('rate_limit_exceeded'))
        self.assertTrue(mail.run_once(self.path, fixtures.AT, rejected))
        self.fixture.enqueue()
        accepted = BillingProvider(limit=1)
        self.assertTrue(mail.run_once(self.path, fixtures.AT, accepted))
        self.assertFalse(mail.run_once(self.path, fixtures.AT + timedelta(seconds=31), accepted))
        self.assertEqual(len(accepted.sent), 1)
        self.assertEqual(self.fixture.count('SELECT sum(counted)FROM mail_attempts'), 1)


if __name__ == '__main__':
    unittest.main()
