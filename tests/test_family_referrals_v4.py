"""Actual family/cart/payment/ledger compensation, isolated SQLite fixtures only."""
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import platform_api as api, family_accounts as family, payments, family_cart
from backend import family_referrals as refs, subscription_reversals as rev
from backend.database import initialize
from backend.arena import Arena
from backend.staff_api import create_first_admin
from backend.website_legal import VERSION
from backend.member_entitlements import snapshot
from backend.learning_update import membership
from backend.entitlement_ledger import spend


class FamilyClient:
    def __init__(self,server):
        self.server=server;self.client_address=('ref-test-'+secrets.token_hex(5),1234)
        self.headers={'Host':'localhost:8765','Origin':'http://localhost:8765'};self.api_headers={};self.context='';self.csrf=''
    def call(self,action,body=None):
        self.path='/api/family/'+action;self.command='GET'if body is None else 'POST'
        self.headers.update({'X-CSRF-Token':self.csrf,'X-Family-Context':self.context})
        result,status=family.request(self,self.command,self.path,body)
        cookie=self.api_headers.pop('Set-Cookie',None)
        if cookie:self.headers['Cookie']=cookie.split(';')[0]
        self.context=result.get('context',self.context);self.csrf=result.get('csrf',self.csrf)
        return result


class FamilyReferralTests(unittest.TestCase):
    def setUp(self):
        root=Path('/qa/test-databases')if Path('/qa').exists()else Path(__file__).resolve().parents[2]/'test-databases'
        root.mkdir(exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'test.sqlite3';initialize(self.path);api.initialize_catalog(self.path)
        self.server=SimpleNamespace(database_path=self.path,review_upgrades=False,arena=Arena())
        patcher=patch.object(api,'ITERATIONS',1000);patcher.start();self.addCleanup(patcher.stop)
        self.admin={'id':create_first_admin(self.path,'admin-test','Admin QA','test-admin-password'),'role':'admin'}
        self.env={'MAM_TOAN_SEPAY_ENABLED':'1','MAM_TOAN_SEPAY_WEBHOOK_SECRET':'isolated-referral-qa-signature-key-20261211','MAM_TOAN_BANK_ID':'ACB','MAM_TOAN_BANK_ACCOUNT':'123456789','MAM_TOAN_BANK_NAME':'QA ONLY'}
        env=patch.dict(os.environ,self.env);env.start();self.addCleanup(env.stop)

    def parent(self,code='',children=1):
        c=FamilyClient(self.server);email=secrets.token_hex(8)+'@example.test'
        c.call('register',{'email':email,'password':'test-family-password','requestKey':secrets.token_hex(16),'referralCode':code,
                          'legalConsent':{'accepted':True,'version':VERSION,'name':'Ba mẹ QA','contact':email,'role':'parent'}})
        # Referral/refund fixtures represent families beyond their signup week.
        fid=c.call('state')['family']['id']
        with api.connect(self.path,True)as db:
            db.execute('UPDATE family_signup_trials_v1 SET starts_at=?,ends_at=?WHERE family_id=?',(api.stamp(api.now()-timedelta(days=8)),api.stamp(api.now()-timedelta(days=1)),fid))
        state=c.call('parent/unlock',{'password':'test-family-password'})
        for i in range(children):
            state=c.call('children/add',{'requestKey':secrets.token_hex(16),'name':'Con QA '+str(i+1),'grade':5,'birthYear':api.academic()[0]-10,'mascot':'sprout','pin':'4321',
                                       'legalConsent':{'accepted':True,'version':VERSION,'name':'Ba mẹ QA','contact':email,'role':'parent'}})
        return c,state

    def cart(self,c,state,plan='VIP',period='month',multiple=False):
        cart=c.call('cart')['cart'];children=state['children'] if multiple else state['children'][:1]
        for index,ch in enumerate(children):
            cart=c.call('cart/items/upsert',{'studentId':ch['id'],'plan':plan if index==0 else 'VIP+','period':period,'revision':cart['revision']})['cart']
        quote=c.call('cart/preview',{'revision':cart['revision']})
        body={'revision':cart['revision'],'checkout':{'accepted':True,'policyVersion':quote['preview']['policyVersion'],'quoteHash':quote['quoteHash'],'purchaser':{'name':'Ba mẹ QA','contact':'qa@example.test','relationship':'parent','representativeDeclared':True}}}
        return c.call('cart/checkout',body)['order']

    def settle(self,order,source='staff'):
        with api.connect(self.path,True)as db:
            return payments.settle_order(db,db.execute('SELECT * FROM family_cart_orders WHERE id=?',(order['id'],)).fetchone(),source)

    def webhook(self,order,identity):
        raw=json.dumps({'id':identity,'gateway':'ACB','accountNumber':self.env['MAM_TOAN_BANK_ACCOUNT'],'content':order['reference'],'transferType':'in','referenceCode':'QA-'+str(identity),'transferAmount':order['amount']}).encode()
        ts=str(int(time.time()));sig=hmac.new(self.env['MAM_TOAN_SEPAY_WEBHOOK_SECRET'].encode(),ts.encode()+b'.'+raw,hashlib.sha256).hexdigest()
        return payments.receive_webhook(self.path,{'Content-Type':'application/json','X-SePay-Timestamp':ts,'X-SePay-Signature':'sha256='+sig},raw)

    def linked(self,children=1,plan='VIP',period='month'):
        inviter,si=self.parent(children=2);code=inviter.call('referrals')['code'];buyer,sb=self.parent(code,children)
        order=self.cart(buyer,sb,plan,period,multiple=children>1);self.settle(order)
        return inviter,si,buyer,sb,order

    def getreward(self,c):return c.call('referrals')['rewards'][0]

    def test_order_batch_matches_legacy_paid_reversed_cancelled_review_and_owner_scope(self):
        from order_view_reference import order_view as legacy_order_view
        buyer,state=self.parent(children=2);paid=self.cart(buyer,state,multiple=True);self.settle(paid)
        with api.connect(self.path)as db:grant=db.execute('SELECT grant_order_id FROM family_cart_order_items WHERE order_id=?ORDER BY student_id LIMIT 1',(paid['id'],)).fetchone()[0]
        self.reverse(grant)
        for _ in range(20):
            order=self.cart(buyer,state,multiple=True);buyer.call('cart/orders/'+str(order['id'])+'/cancel',{})
        pending=self.cart(buyer,state,multiple=True);self.webhook({**pending,'amount':pending['amount']+1},89151)
        other,other_state=self.parent();foreign=self.cart(other,other_state)
        with api.connect(self.path)as db:
            fid=buyer.call('state')['family']['id']
            orders=db.execute('SELECT *FROM family_cart_orders WHERE family_id=?ORDER BY id DESC',(fid,)).fetchall()
            expected=[legacy_order_view(db,order)for order in orders]
            class Count:
                calls=0
                def execute(self,*args):self.calls+=1;return db.execute(*args)
            counter=Count();actual=family_cart.order_views(counter,orders)
            self.assertEqual(actual,expected);self.assertEqual(counter.calls,3)
            self.assertEqual(family_cart.order_views(counter,[]),[]);self.assertEqual(counter.calls,3)
        own=buyer.call('cart/orders')['orders'];self.assertEqual(len(own),20)
        self.assertNotIn(foreign['id'],{r['id']for r in own})
        with self.assertRaises(api.APIError):buyer.call('cart/orders/'+str(foreign['id']))
    def ids(self,sid):
        with api.connect(self.path)as db:return db.execute('SELECT account_id FROM students WHERE id=?',(sid,)).fetchone()[0]
    def reverse(self,oid):
        with api.connect(self.path,True)as db:
            p=rev.preview(db,oid);return rev.reverse(db,self.admin,{'orderId':oid,'previewToken':p.get('previewToken'),'reason':'Hoàn tiền QA','confirm':'HUY GOI'})

    def test_one_calendar_month_vip_plus_from_annual_parent_only(self):
        inviter,si,buyer,sb,order=self.linked(children=2,plan='VIP+',period='year')
        data=inviter.call('referrals');self.assertEqual(len(data['rewards']),1);self.assertEqual(data['rewards'][0]['tier'],'VIP+')
        self.assertEqual(data['rewards'][0]['status'],'available')
        rid=data['rewards'][0]['id'];sid=si['children'][1]['id'];p=inviter.call('referrals/preview',{'rewardId':rid,'childId':sid})
        start=datetime.fromisoformat(p['startsAt'].replace('Z','+00:00'));end=datetime.fromisoformat(p['endsAt'].replace('Z','+00:00'))
        self.assertTrue(28<=(end-start).days<=31)
        inviter.call('referrals/apply',{'rewardId':rid,'childId':sid,'previewToken':p['previewToken']})
        with api.connect(self.path,True)as db:
            self.assertEqual(membership(db,{'account_id':self.ids(sid)}),'VIP+')
            self.assertEqual(snapshot(db,sid)['balances']['question_advanced']['remaining'],100)
            self.assertEqual(snapshot(db,sid)['balances']['question_thinking']['remaining'],10)
        self.assertFalse(self.settle(order));self.assertEqual(len(inviter.call('referrals')['rewards']),1)

    def test_wallet_pack_first_does_not_consume_first_subscription(self):
        # Only the publication inventory is synthetic; pricing, checkout,
        # grants, settlement and first-paid attribution remain real code.
        from backend import purchased_credits
        original=purchased_credits.catalogue
        def published_catalogue(*args,**kwargs):
            result=original(*args,**kwargs)
            for p in result['products']:
                p.update(eligible=True,eligibleCounts=[10],sourceQuestionCount=100,scopeLabel='Kho QA tổng hợp',reason='')
            return result
        gate=patch.object(purchased_credits,'catalogue',side_effect=published_catalogue);gate.start();self.addCleanup(gate.stop)
        inviter,si=self.parent();buyer,sb=self.parent(inviter.call('referrals')['code']);sid=sb['children'][0]['id']
        cart=buyer.call('cart')['cart'];cart=buyer.call('cart/items/upsert',{'revision':cart['revision'],'studentId':sid,'type':'credits','sku':'advanced-100','quantity':1})['cart']
        q=buyer.call('cart/preview',{'revision':cart['revision']});order=buyer.call('cart/checkout',{'revision':cart['revision'],'checkout':{'accepted':True,'policyVersion':q['preview']['policyVersion'],'quoteHash':q['quoteHash'],'purchaser':{'name':'Ba mẹ QA','contact':'qa@example.test','relationship':'parent','representativeDeclared':True}}})['order'];self.settle(order)
        self.assertFalse(inviter.call('referrals')['rewards']);self.assertTrue(buyer.call('referrals')['eligible'])
        sub=self.cart(buyer,sb);self.settle(sub);self.assertEqual(len(inviter.call('referrals')['rewards']),1)

    def test_webhook_retries_and_other_children_do_not_duplicate_reward(self):
        i,si=self.parent();b,sb=self.parent(i.call('referrals')['code'],2);o=self.cart(b,sb,multiple=True)
        with ThreadPoolExecutor(2)as pool:list(pool.map(lambda _:self.webhook(o,8712),range(2)))
        self.webhook(o,8713);self.assertEqual(len(i.call('referrals')['rewards']),1)
        nexto=self.cart(b,sb,plan='VIP+');self.settle(nexto);self.assertEqual(len(i.call('referrals')['rewards']),1)

    def test_reverse_unused_voucher_notifies_both_once_and_prevents_reuse(self):
        i,si,b,sb,o=self.linked();r=self.getreward(i);self.reverse_source=r['id']
        result=self.reverse(self._source(r['id']));self.assertTrue(result['rewardRevoked'])
        self.assertEqual(self.getreward(i)['status'],'revoked')
        with self.assertRaises(api.APIError):i.call('referrals/preview',{'rewardId':r['id'],'childId':si['children'][0]['id']})
        n1=len(i.call('referrals')['notices']);n2=len(b.call('referrals')['notices']);self.reverse(self._source(r['id']))
        self.assertEqual(len(i.call('referrals')['notices']),n1);self.assertEqual(len(b.call('referrals')['notices']),n2)
        other=self.cart(b,sb,plan='VIP+');self.settle(other);self.assertEqual(len(i.call('referrals')['rewards']),1)
        with api.connect(self.path)as db:self.assertEqual(db.execute('pragma integrity_check').fetchone()[0],'ok');self.assertFalse(db.execute('pragma foreign_key_check').fetchall())

    def _source(self,rid):
        with api.connect(self.path)as db:return db.execute('SELECT order_id FROM family_referral_rewards_v4 WHERE id=?',(rid,)).fetchone()[0]

    def test_reverse_applied_voucher_removes_unused_wallet_keeps_progress_and_purchased_credits(self):
        i,si,b,sb,o=self.linked(plan='VIP+');r=self.getreward(i);sid=si['children'][0]['id'];p=i.call('referrals/preview',{'rewardId':r['id'],'childId':sid});i.call('referrals/apply',{**p,'childId':sid})
        with api.connect(self.path,True)as db:
            from backend.entitlement_ledger import grant
            grant(db,sid,'question_advanced','paid-fixture:unrelated',50,api.stamp())
            spend(db,sid,'question_advanced','qa-spend-10',10,api.stamp())
            before=db.execute('SELECT count(*) FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0]
        self.reverse(self._source(r['id']))
        with api.connect(self.path,True)as db:
            self.assertEqual(membership(db,{'account_id':self.ids(sid)}),'Free')
            self.assertEqual(snapshot(db,sid)['balances']['question_advanced']['remaining'],50)
            self.assertEqual(snapshot(db,sid)['balances']['question_thinking']['remaining'],0)
            self.assertEqual(snapshot(db,sid)['balances']['mascot']['remaining'],0)
            self.assertEqual(db.execute('SELECT count(*)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],before)

    def test_reverse_first_paid_keeps_later_paid_duration(self):
        i,si,b,sb,o=self.linked();rid=self.getreward(i)['id'];oid=self._source(rid)
        later=self.cart(b,sb,plan='VIP+',period='year');self.settle(later)
        self.reverse(oid);aid=self.ids(sb['children'][0]['id'])
        with api.connect(self.path,True)as db:
            self.assertEqual(membership(db,{'account_id':aid}),'VIP+')
            state=rev.dates(db,aid);start=api.now();end=datetime.fromisoformat(state['vip_plus_expires_at'].replace('Z','+00:00'))
            self.assertGreater((end-start).days,360)
            self.assertEqual(snapshot(db,sb['children'][0]['id'])['balances']['question_thinking']['remaining'],10)

    def test_gift_waits_behind_existing_paid_and_activates_on_boundary(self):
        i,si,b,sb,o=self.linked();own=self.cart(i,si,plan='VIP+');self.settle(own);r=self.getreward(i);sid=si['children'][0]['id'];p=i.call('referrals/preview',{'rewardId':r['id'],'childId':sid});i.call('referrals/apply',p)
        aid=self.ids(sid)
        with api.connect(self.path)as db:self.assertGreaterEqual(p['startsAt'],rev.dates(db,aid)['vip_plus_expires_at'])
        edge=datetime.fromisoformat(p['startsAt'].replace('Z','+00:00'))+timedelta(seconds=1)
        with patch.object(api,'now',return_value=edge),api.connect(self.path,True)as db:
            self.assertEqual(membership(db,{'account_id':aid}),'VIP');self.assertEqual(snapshot(db,sid)['balances']['question_advanced']['remaining'],100)

    def test_child_and_foreign_parent_cannot_apply_or_manage(self):
        i,si,b,sb,o=self.linked();r=self.getreward(i)
        with self.assertRaises(api.APIError):b.call('referrals/preview',{'rewardId':r['id'],'childId':sb['children'][0]['id']})
        with self.assertRaises(api.APIError):i.call('referrals/preview',{'rewardId':r['id'],'childId':sb['children'][0]['id']})
        i.call('select',{'childId':si['children'][0]['id'],'pin':'4321'})
        with self.assertRaises(api.APIError):i.call('referrals')

    def test_attribution_self_invalid_and_late_rejected(self):
        i,si=self.parent();code=i.call('referrals')['code']
        with self.assertRaises(api.APIError):i.call('referrals/attribute',{'code':code})
        with self.assertRaises(api.APIError):i.call('referrals/attribute',{'code':'5BXXXXXXXXXX'})
        b,sb=self.parent();self.settle(self.cart(b,sb))
        with self.assertRaises(api.APIError):b.call('referrals/attribute',{'code':code})

    def test_apply_race_and_replay_cannot_move_to_another_child(self):
        i,si,b,sb,o=self.linked();r=self.getreward(i);fid=self._fid(i);sid=si['children'][0]['id']
        with api.connect(self.path)as db:p=refs.preview(db,fid,{'rewardId':r['id'],'childId':sid})
        def activate(_):
            with api.connect(self.path,True)as db:return refs.apply(db,fid,p)
        with ThreadPoolExecutor(2)as pool:result=list(pool.map(activate,range(2)))
        self.assertTrue(all(x['applied']for x in result))
        with self.assertRaises(api.APIError):i.call('referrals/preview',{'rewardId':r['id'],'childId':si['children'][1]['id']})

    def _fid(self,client):
        with api.connect(self.path)as db:return family._row(client,db)['family_id']

    def test_request_does_not_change_rights_admin_preview_required(self):
        i,si,b,sb,o=self.linked();oid=self._source(self.getreward(i)['id']);aid=self.ids(sb['children'][0]['id'])
        b.call('subscription-requests',{'orderId':oid,'kind':'refund','message':'Xin hoàn giao dịch QA'})
        with api.connect(self.path,True)as db:
            self.assertEqual(membership(db,{'account_id':aid}),'VIP');self.assertEqual(len(rev.admin_requests(db)),1)
            with self.assertRaises(api.APIError):rev.reverse(db,self.admin,{'orderId':oid,'reason':'QA rollback','confirm':'HUY GOI'})
            p=rev.preview(db,oid)
            with self.assertRaises(api.APIError):rev.reverse(db,{'id':self.admin['id'],'role':'teacher'},{**p,'confirm':'HUY GOI','reason':'QA rollback'})
        self.reverse(oid)
        with api.connect(self.path)as db:self.assertIsNotNone(rev.admin_requests(db)[0]['resolved_at'])

    def test_manual_account_change_conflicts_instead_of_overwriting(self):
        i,si,b,sb,o=self.linked();oid=self._source(self.getreward(i)['id']);aid=self.ids(sb['children'][0]['id'])
        with api.connect(self.path,True)as db:db.execute('UPDATE accounts SET vip_expires_at=? WHERE id=?',('2040-01-01T00:00:00Z',aid))
        with self.assertRaises(api.APIError):self.reverse(oid)

    def test_receipts_and_original_paid_periods_remain_byte_identical_after_reverse(self):
        i,si,b,sb,o=self.linked();oid=self._source(self.getreward(i)['id'])
        self.webhook(o,99213)
        with api.connect(self.path)as db:
            before=tuple(db.execute('SELECT * FROM payment_orders WHERE id=?',(oid,)).fetchone())
            purchase=[tuple(r)for r in db.execute('SELECT * FROM vip_purchases ORDER BY id')]
        self.reverse(oid)
        with api.connect(self.path)as db:
            self.assertEqual(tuple(db.execute('SELECT * FROM payment_orders WHERE id=?',(oid,)).fetchone()),before)
            self.assertEqual([tuple(r)for r in db.execute('SELECT * FROM vip_purchases ORDER BY id')],purchase)
        self.webhook(o,99214)
        with api.connect(self.path,True)as db:self.assertEqual(membership(db,{'account_id':self.ids(sb['children'][0]['id'])}),'Free')

    def test_expired_reward_can_be_revoked_without_inventing_negative_balance(self):
        i,si,b,sb,o=self.linked();r=self.getreward(i);sid=si['children'][0]['id'];p=i.call('referrals/preview',{'rewardId':r['id'],'childId':sid});i.call('referrals/apply',p)
        future=datetime.fromisoformat(p['endsAt'].replace('Z','+00:00'))+timedelta(days=1)
        with patch.object(api,'now',return_value=future):self.reverse(self._source(r['id']))
        self.assertEqual(self.getreward(i)['status'],'revoked')
        with patch.object(api,'now',return_value=future),api.connect(self.path,True)as db:
            self.assertTrue(all(v['remaining']>=0 for v in snapshot(db,sid)['balances'].values()))

    def test_refund_apply_race_always_ends_with_revoked_reward(self):
        i,si,b,sb,o=self.linked();r=self.getreward(i);fid=self._fid(i);sid=si['children'][0]['id'];oid=self._source(r['id'])
        with api.connect(self.path)as db:p=refs.preview(db,fid,{'rewardId':r['id'],'childId':sid})
        def activate():
            try:
                with api.connect(self.path,True)as db:refs.apply(db,fid,p)
            except api.APIError:return 'rejected'
        def undo():return self.reverse(oid)
        with ThreadPoolExecutor(2)as pool:
            futures=[pool.submit(activate),pool.submit(undo)];[f.result()for f in futures]
        self.assertEqual(self.getreward(i)['status'],'revoked')
        with api.connect(self.path,True)as db:
            self.assertEqual(membership(db,{'account_id':self.ids(sid)}),'Free')
            self.assertEqual(snapshot(db,sid)['balances']['question_advanced']['remaining'],0)

    def test_two_paid_orders_on_different_children_only_one_parent_reward(self):
        i,si=self.parent();b,sb=self.parent(i.call('referrals')['code'],2);fids=[]
        with api.connect(self.path,True)as db:
            for ch in sb['children']:
                aid=db.execute('SELECT account_id FROM students WHERE id=?',(ch['id'],)).fetchone()[0]
                oid=db.execute("INSERT INTO payment_orders(account_id,reference,amount,created_at,kind,vip_months,vip_unit_price,subscription_plan,subscription_period) VALUES(?,?,100000,?,'vip',1,100000,'VIP','month')",(aid,'BM'+secrets.token_hex(10).upper(),api.stamp())).lastrowid
                fids.append(oid)
        def settle(oid):
            with api.connect(self.path,True)as db:return payments.settle_order(db,db.execute('SELECT * FROM payment_orders WHERE id=?',(oid,)).fetchone(),'staff')
        with ThreadPoolExecutor(2)as pool:list(pool.map(settle,fids))
        self.assertEqual(len(i.call('referrals')['rewards']),1)

    def test_transaction_failure_rolls_back_both_accounts_and_notifications(self):
        i,si,b,sb,o=self.linked();r=self.getreward(i);oid=self._source(r['id']);before=i.call('referrals')
        with self.assertRaises(RuntimeError),patch.object(refs,'notice',side_effect=RuntimeError('QA transactional failure')):
            self.reverse(oid)
        self.assertEqual(i.call('referrals')['rewards'],before['rewards'])
        self.assertEqual(i.call('referrals')['notices'],before['notices'])
        with api.connect(self.path)as db:self.assertFalse(db.execute('SELECT 1 FROM subscription_reversals_v4 WHERE order_id=?',(oid,)).fetchone())

    def test_preview_cannot_be_reused_after_a_later_purchase(self):
        i,si,b,sb,o=self.linked();r=self.getreward(i);oid=self._source(r['id'])
        with api.connect(self.path)as db:p=rev.preview(db,oid)
        self.settle(self.cart(b,sb,period='year'))
        with api.connect(self.path,True)as db:
            with self.assertRaises(api.APIError):rev.reverse(db,self.admin,{'orderId':oid,'previewToken':p['previewToken'],'reason':'QA hủy','confirm':'HUY GOI'})

if __name__=='__main__':unittest.main()
