"""Payment reconciliation after referral retirement preserves historical attribution."""
from legacy_referral_fixture import historical_referral, release_bot
import secrets
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

from backend.arena import Arena
from backend.database import initialize
from backend.platform_api import APIError, academic, connect, now, seed_catalog, stamp
from backend.staff_api import create_first_admin
from test_platform_api import Client as StudentClient
from test_staff_api import StaffClient
import test_staff_api as support


class PaymentReferrerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = Path(__file__).resolve().parents[1] / 'work'
        scratch.mkdir(exist_ok=True)
        cls.directory = tempfile.TemporaryDirectory(prefix='payment-referrer-tests-', dir=scratch)
        cls.path = Path(cls.directory.name) / 'payments.sqlite3'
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

    def student(self, name='Mầm Xanh', invite=''):
        client = StudentClient(self.server)
        state = client.call('auth/register', {
            'login': 'referrer-' + secrets.token_hex(7), 'password': secrets.token_urlsafe(20),
            'name': name, 'birthYear': academic()[0] - 10, 'inviteCode': invite})
        with connect(self.path) as db:
            sid = db.execute('SELECT id FROM students WHERE account_id=?', (state['account']['id'],)).fetchone()[0]
        return client, state, sid

    def referred_payment(self, name='Mầm Xanh'):
        inviter, inviter_state, _ = self.student(name)
        student, state, sid = self.student('Lá Non')
        historical_referral(self.path,inviter_state['account']['id'],state['account']['id'])
        order = student.call('payments', {})['order']
        return inviter, inviter_state, student, state, sid, order

    def payment(self, identity, **query):
        result = self.admin.call('payments?' + urlencode(query))
        return next(row for row in result['rows'] if row['id'] == identity)

    def test_retired_referrer_projection_keeps_payer_reconciliation(self):
        _, inviter, _, payer, _, order = self.referred_payment()
        row = self.payment(order['id'], q=order['reference'])
        self.assertEqual(row['login_identifier'],payer['account']['login'])
        self.assertEqual(row['full_name'],'Lá Non')
        self.assertNotIn('referrer',row)
        self.assertFalse(any(key.startswith('referrer_') for key in row))
        with connect(self.path) as db:
            before=tuple(db.execute('SELECT * FROM account_referrals WHERE invitee_account_id=?',(payer['account']['id'],)).fetchone())
        student,state,_=self.student()
        ordinary=student.call('payments',{})['order']
        self.assertNotIn('referrer',self.payment(ordinary['id'],q=state['account']['login']))
        with connect(self.path) as db:
            self.assertEqual(tuple(db.execute('SELECT * FROM account_referrals WHERE invitee_account_id=?',(payer['account']['id'],)).fetchone()),before)

    def test_membership_uses_current_expiry_and_entitlement_dates(self):
        client, inviter, _, _, _, order = self.referred_payment()
        identity = inviter['account']['id']
        with connect(self.path, True) as db:
            db.execute('UPDATE accounts SET vip_expires_at=? WHERE id=?', (stamp(now() - timedelta(days=1)), identity))
            db.execute("INSERT INTO access_entitlements(account_id,kind,starts_at) VALUES (?,'internal',?)",
                       (identity, stamp(now() + timedelta(days=1))))
        self.assertEqual(client.call('session')['account']['membership'], 'Free')
        with connect(self.path, True) as db:
            db.execute('UPDATE accounts SET vip_expires_at=? WHERE id=?', (stamp(now() + timedelta(days=10)), identity))
        self.assertEqual(client.call('session')['account']['membership'], 'VIP')
        with connect(self.path, True) as db:
            entitlement = db.execute("INSERT INTO access_entitlements(account_id,kind,starts_at) VALUES (?,'internal',?)",
                                     (identity, stamp(now() - timedelta(days=2)))).lastrowid
        self.assertEqual(client.call('session')['account']['membership'], 'SVip')
        with connect(self.path, True) as db:
            db.execute('UPDATE access_entitlements SET ends_at=? WHERE id=?', (stamp(now() - timedelta(days=1)), entitlement))
        self.assertEqual(client.call('session')['account']['membership'], 'VIP')

    def test_payer_search_paginates_without_duplicates_and_referrer_filter_is_retired(self):
        _, inviter, _, payer, _, order = self.referred_payment()
        prefix='PAGE-'+secrets.token_hex(6)
        with connect(self.path,True) as db:
            db.executemany("INSERT INTO payment_orders(account_id,reference,amount,created_at,status) VALUES (?,?,100000,?,'cancelled')",
                [(payer['account']['id'],f'{prefix}-{index:02}',stamp()) for index in range(26)])
        login=payer['account']['login']
        first=self.admin.call('payments?'+urlencode({'q':login}))
        second=self.admin.call('payments?'+urlencode({'q':login,'page':2}))
        self.assertEqual((first['total'],second['total']),(27,27))
        self.assertEqual((len(first['rows']),len(second['rows'])),(25,2))
        ids=[r['id'] for r in first['rows']+second['rows']]
        self.assertEqual(len(set(ids)),27)
        self.assertEqual(ids,sorted(ids,reverse=True))
        self.assertEqual(self.admin.call('payments?'+urlencode({'q':prefix+'-00'}))['total'],1)
        self.assertEqual(self.admin.call('payments?'+urlencode({'q':inviter['account']['login']}))['total'],0)
        self.assertEqual(self.admin.call('payments?'+urlencode({'q':"' OR 1=1 --"}))['total'],0)
        for filters in ({'referrer':inviter['account']['login']},{'q':login,'referrer':'Mầm Xanh'},{'referrer':"' OR 1=1 --"}):
            with self.assertRaises(APIError) as retired:self.admin.call('payments?'+urlencode(filters))
            self.assertEqual(retired.exception.status,410)

    def test_receipts_and_tuition_preserve_history_without_referral_rewards(self):
        for svip in (False,True):
            inviter_client,inviter,student,payer,sid,order=self.referred_payment()
            if svip:
                with connect(self.path,True) as db:
                    db.execute("INSERT INTO access_entitlements(account_id,kind,starts_at) VALUES (?,'internal',?)",(inviter['account']['id'],stamp(now()-timedelta(days=1))))
            with connect(self.path) as db:
                history=tuple(db.execute('SELECT * FROM account_referrals WHERE invitee_account_id=?',(payer['account']['id'],)).fetchone())
            body={'reference':order['reference'],'amount':order['amount']}
            self.admin.call(f'payments/{order["id"]}/confirm',body)
            self.assertEqual(inviter_client.call('session')['account']['membership'],'SVip' if svip else 'Free')
            self.assertEqual(inviter_client.call('session')['account']['notificationTotal'],0)
            self.assertNotIn('referrer',self.payment(order['id'],q=order['reference']))
            renewal=student.call('payments',{})['order']
            self.assertNotIn('referrer',self.payment(renewal['id'],q=renewal['reference']))
            teacher,user=support.StaffTests.teacher(self)
            group=support.StaffTests.classroom(self,user)
            self.admin.call(f'classes/{group["id"]}/enroll',{'studentId':sid,'action':'enroll'})
            with connect(self.path,True) as db:
                fee_id=db.execute('INSERT INTO class_fees(class_id,student_id,month,amount) VALUES (?,?,?,?)',(group['id'],sid,'2026-11',200000)).lastrowid
            fee=student.call('payments',{'feeId':fee_id})['order']
            row=self.payment(fee['id'],q=fee['reference'])
            self.assertEqual((row['month'],row['class_name']),('2026-11',group['name']))
            self.assertNotIn('referrer',row)
            with connect(self.path) as db:
                before={t:[tuple(r) for r in db.execute(f'SELECT * FROM {t} ORDER BY id')] for t in ('account_referrals','vip_purchases','notifications','payment_orders')}
            self.payment(fee['id'],q=fee['reference'])
            self.admin.call(f'payments/{order["id"]}/confirm',body)
            with connect(self.path) as db:
                after={t:[tuple(r) for r in db.execute(f'SELECT * FROM {t} ORDER BY id')] for t in before}
                self.assertEqual(tuple(db.execute('SELECT * FROM account_referrals WHERE invitee_account_id=?',(payer['account']['id'],)).fetchone()),history)
            self.assertEqual(before,after)

    def test_admin_only_and_legacy_payer_nickname_is_masked(self):
        _,inviter,_,payer,_,order=self.referred_payment()
        teacher,_=support.StaffTests.teacher(self)
        with self.assertRaises(APIError) as denied:
            teacher.call('payments?'+urlencode({'q':order['reference']}))
        self.assertEqual(denied.exception.status,403)
        with connect(self.path,True) as db:
            db.execute('UPDATE students SET full_name=? WHERE account_id=?',('<script>alert(1)</script>',payer['account']['id']))
        row=self.payment(order['id'],q=order['reference'])
        self.assertEqual(row['full_name'],'Bạn học')
        self.assertEqual(row['login_identifier'],payer['account']['login'])
        self.assertNotIn('referrer',row)
        with connect(self.path) as db:
            self.assertEqual(db.execute('SELECT full_name FROM students WHERE account_id=?',(payer['account']['id'],)).fetchone()[0],'<script>alert(1)</script>')
