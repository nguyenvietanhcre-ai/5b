"""Retired support endpoint rejects writes while preserving historical rewards."""
import secrets
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from backend.arena import Arena
from backend.database import initialize
from backend.platform_api import APIError, connect, now, seed_catalog, stamp
from backend.staff_api import create_first_admin
import test_payment_referrers as payment_support
from test_staff_api import StaffClient
import test_staff_api as support


class ReferralSupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = Path(__file__).resolve().parents[1] / 'work'
        work.mkdir(exist_ok=True)
        cls.directory = tempfile.TemporaryDirectory(prefix='referral-support-tests-', dir=work)
        cls.path = Path(cls.directory.name) / 'support.sqlite3'
        initialize(cls.path)
        seed_catalog(cls.path)
        cls.password = secrets.token_urlsafe(20)
        create_first_admin(cls.path, 'admin', 'Quản trị thử', cls.password)
        cls.server = SimpleNamespace(database_path=cls.path, review_upgrades=False, arena=Arena())

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def setUp(self):
        self.admin = StaffClient(self.server)
        self.admin.call('login', {'login': 'admin', 'password': self.password})

    student = payment_support.PaymentReferrerTests.student
    referred_payment = payment_support.PaymentReferrerTests.referred_payment
    payment = payment_support.PaymentReferrerTests.payment

    def eligible(self):
        inviter,state,student,payer,sid,order=self.referred_payment()
        self.admin.call(f'payments/{order["id"]}/confirm',{'reference':order['reference'],'amount':order['amount']})
        # Simulate an imported historical assisted reward; this is not a new grant.
        with connect(self.path,True) as db:
            purchase=db.execute('SELECT id FROM vip_purchases WHERE account_id=?',(payer['account']['id'],)).fetchone()[0]
            referral=db.execute('SELECT id FROM account_referrals WHERE invitee_account_id=?',(payer['account']['id'],)).fetchone()[0]
            db.execute("UPDATE account_referrals SET reward_status='customer_service',qualifying_purchase_id=?,first_vip_upgraded_at=? WHERE id=?",(purchase,stamp(),referral))
        return inviter,state,student,payer,sid,order,referral

    def confirm(self, referral, account, client=None):
        return (client or self.admin).call(f'referrals/{referral}/confirm-support', {'referrerAccountId': account})

    def financial(self):
        with connect(self.path) as db:
            return {table: [tuple(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY id')]
                    for table in ('accounts', 'access_entitlements', 'account_referrals', 'vip_purchases',
                                  'payment_orders', 'class_fees', 'notifications')}

    def test_retired_confirmation_preserves_financial_and_historical_rows(self):
        _,state,_,_,_,_,referral=self.eligible()
        before=self.financial()
        with self.assertRaises(APIError) as retired:self.confirm(referral,state['account']['id'])
        self.assertEqual(retired.exception.status,410)
        self.assertEqual(self.financial(),before)
        initialize(self.path);initialize(self.path)
        self.assertEqual(self.financial(),before)

    def test_retries_and_another_admin_cannot_reactivate_support(self):
        _,state,student,_,_,order,referral=self.eligible()
        renewal=student.call('payments',{})['order']
        login,password='second-admin-'+secrets.token_hex(5),secrets.token_urlsafe(20)
        self.admin.call('users',{'login':login,'fullName':'Admin thứ hai','role':'admin','status':'active','password':password})
        other=StaffClient(self.server);other.call('login',{'login':login,'password':password})
        before=self.financial()
        for actor in (self.admin,self.admin,other):
            with self.assertRaises(APIError) as retired:self.confirm(referral,state['account']['id'],actor)
            self.assertEqual(retired.exception.status,410)
        self.assertEqual(self.financial(),before)
        self.assertNotIn('referrer',self.payment(order['id'],q=order['reference']))
        self.assertNotIn('referrer',self.payment(renewal['id'],q=renewal['reference']))
        with connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM referral_reward_confirmations WHERE referral_id=?',(referral,)).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM staff_audit_log WHERE entity='referral_reward' AND entity_id=?",(str(referral),)).fetchone()[0],0)

    def test_auth_csrf_and_teacher_gates_precede_retirement_response(self):
        _,state,_,_,_,_,referral=self.eligible()
        teacher,_=support.StaffTests.teacher(self)
        csrf=StaffClient(self.server);csrf.headers['Cookie']=self.admin.headers['Cookie']
        for client,status in ((StaffClient(self.server),401),(teacher,403),(csrf,403)):
            with self.assertRaises(APIError) as denied:self.confirm(referral,state['account']['id'],client)
            self.assertEqual(denied.exception.status,status)
        before=self.financial()
        for identity,account in ((referral,state['account']['id']+99999),(999999999,state['account']['id']),(referral,None),(referral,True),(referral,'1'),(referral,0)):
            with self.assertRaises(APIError) as retired:self.confirm(identity,account)
            self.assertEqual(retired.exception.status,410)
        self.assertEqual(self.financial(),before)

    def test_all_historical_reward_statuses_remain_closed_to_new_confirmation(self):
        _,state,_,_,_,_,referral=self.eligible()
        with connect(self.path) as db:
            purchase=db.execute('SELECT qualifying_purchase_id FROM account_referrals WHERE id=?',(referral,)).fetchone()[0]
        for status in ('pending','granted','customer_service'):
            with connect(self.path,True) as db:
                db.execute('UPDATE account_referrals SET reward_status=?,qualifying_purchase_id=?,first_vip_upgraded_at=?,reward_granted_at=? WHERE id=?',
                    (status,None if status=='pending' else purchase,None if status=='pending' else stamp(),stamp() if status=='granted' else None,referral))
            before=self.financial()
            with self.assertRaises(APIError) as retired:self.confirm(referral,state['account']['id'])
            self.assertEqual(retired.exception.status,410)
            self.assertEqual(self.financial(),before)

    def test_retired_route_does_not_write_and_old_confirmation_remains_immutable(self):
        _,state,_,_,_,_,referral=self.eligible()
        with connect(self.path,True) as db:
            db.execute("CREATE TRIGGER reject_support_audit BEFORE INSERT ON staff_audit_log WHEN NEW.entity='referral_reward' BEGIN SELECT RAISE(ABORT,'QA audit failure'); END")
            db.execute('INSERT INTO referral_reward_confirmations(referral_id,confirmed_at,confirmed_by) VALUES (?,?,1)',(referral,stamp()))
            old=tuple(db.execute('SELECT * FROM referral_reward_confirmations WHERE referral_id=?',(referral,)).fetchone())
        before=self.financial()
        try:
            with self.assertRaises(APIError) as retired:self.confirm(referral,state['account']['id'])
            self.assertEqual(retired.exception.status,410)
            self.assertEqual(self.financial(),before)
        finally:
            with connect(self.path,True) as db:db.execute('DROP TRIGGER reject_support_audit')
        for sql in ('UPDATE referral_reward_confirmations SET confirmed_at=confirmed_at WHERE referral_id=?','DELETE FROM referral_reward_confirmations WHERE referral_id=?'):
            with connect(self.path,True) as db:
                with self.assertRaises(sqlite3.IntegrityError):db.execute(sql,(referral,))
        with connect(self.path) as db:self.assertEqual(tuple(db.execute('SELECT * FROM referral_reward_confirmations WHERE referral_id=?',(referral,)).fetchone()),old)

    def test_retired_history_is_absent_from_sessions_and_preserved_in_database(self):
        inviter,state,student,_,_,_,referral=self.eligible()
        before=self.financial()
        for actor in (inviter,student):
            for path in ('referrals','referrals?page=2'):
                with self.assertRaises(APIError) as retired:actor.call(path)
                self.assertEqual(retired.exception.status,410)
            snapshot=actor.call('session')
            self.assertNotIn('referrals',snapshot['account'])
            self.assertNotIn('referralTotal',snapshot['account'])
            self.assertNotIn('inviteCode',snapshot['state'])
        self.assertEqual(self.financial(),before)


if __name__ == '__main__':
    unittest.main()
