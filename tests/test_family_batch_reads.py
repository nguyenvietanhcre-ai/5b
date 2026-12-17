import unittest
from unittest.mock import patch
from datetime import timedelta
import test_family_child_limit as fixtures
from backend import platform_api as api,family_accounts as family,learning_update,signup_trials,member_entitlements as wallets,game_limits


class FamilyBatchReadsTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.FamilyChildLimitTests('test_first_three_allowed_fourth_rejected_without_orphan_rows')
        self.addCleanup(self.fixture.doCleanups);self.fixture.setUp();self.f=self.fixture
        self.f.add(1);self.f.unlock();self.f.add(2);self.f.add(3)

    def test_batch_rights_trials_wallets_and_daily_caps_match_existing_policies(self):
        with api.connect(self.f.path,True)as db:
            row=family._row(self.f.client,db);children=family._children(db,row)
            db.execute('UPDATE accounts SET vip_expires_at=?WHERE id=?',(api.stamp(api.now()+timedelta(days=2)),children[1]['account_id']))
            tiers=learning_update.memberships(db,children)
            trials=signup_trials.snapshots(db,children)
            batch=wallets.snapshots(db,children,trials=trials)
            for child in children:
                sid=child['student_id'];session=family._mapped(db,row,child)
                self.assertEqual(tiers[child['account_id']],learning_update.membership(db,session))
                self.assertEqual(trials[sid],signup_trials.snapshot(db,sid))
                old=wallets.snapshot(db,sid,reconcile=False);old.pop('serverTime');new=dict(batch[sid]);new.pop('serverTime')
                self.assertEqual(new,old)
            clock=api.now().timestamp()*1000;all_games=game_limits.family_view(db,[c['student_id']for c in children],clock)
            for child in all_games['children']:self.assertEqual(child['games'],game_limits.view(db,child['childId'],clock)['games'])

    def test_overview_read_count_is_constant_for_one_and_three_visible_children(self):
        counts=[]
        with api.connect(self.f.path,True)as db:
            row=family._row(self.f.client,db);children=family._children(db,row)
            for c in children:wallets.sync(db,c['student_id'])
            db.schema_capabilities()
            for selected in(children[:1],children):
                db.invalidate()
                sql=[];db.set_trace_callback(sql.append)
                with patch.object(family,'_children',return_value=selected):result=family._overview(db,row,self.f.client,True,reconcile=False)
                db.set_trace_callback(None)
                self.assertEqual(len(result['overview']),len(selected))
                self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE'))for s in sql))
                counts.append(sum(s.lstrip().upper().startswith('SELECT')for s in sql))
        self.assertEqual(counts[0],counts[1])

    def test_revoked_bonus_or_expired_membership_is_not_cached(self):
        with api.connect(self.f.path,True)as db:
            children=family._children(db,family._row(self.f.client,db));aid=children[-1]['account_id']
            db.execute('UPDATE accounts SET vip_plus_expires_at=?WHERE id=?',(api.stamp(api.now()+timedelta(days=2)),aid))
            self.assertEqual(learning_update.memberships(db,children)[aid],'VIP+')
            db.execute("UPDATE accounts SET vip_plus_expires_at='2000-01-01T00:00:00Z'WHERE id=?",(aid,))
            self.assertEqual(learning_update.memberships(db,children)[aid],'Free')

    def test_legacy_balance_batch_preserves_paid_grants_and_isolates_bad_binding(self):
        from backend import purchased_credits as credits
        with api.connect(self.f.path,True)as db:
            children=family._children(db,family._row(self.f.client,db));ids=[c['student_id']for c in children]
            order=db.execute("INSERT INTO family_cart_orders(family_id,reference,amount,created_at,quote_hash,cart_revision,purchaser_json,checkout_snapshot_json)VALUES(?,'QA-BALANCE-BATCH',50000,?,?,1,'{}','{}')",(self.f.fid,api.stamp(),'0'*64)).lastrowid
            for child in children:
                line=db.execute("INSERT INTO family_cart_product_order_items(order_id,student_id,account_id,type,product_key,product_ref,quantity,cart_item_revision,item_json,pin_json)VALUES(?,?,?,'credits','credits:questions-100','questions-100',1,1,'{}','{}')",(order,child['student_id'],child['account_id'])).lastrowid
                db.execute('INSERT INTO purchased_credit_grants(source_line_id,account_id,student_id,sku,quantity,granted_at)VALUES(?,?,?,\'questions-100\',100,?)',(line,child['account_id'],child['student_id'],api.stamp()))
                db.execute('UPDATE family_cart_product_order_items SET applied_at=?WHERE id=?',(api.stamp(),line))
            db.execute("UPDATE family_cart_orders SET status='paid',paid_at=?WHERE id=?",(api.stamp(),order))
            expected={sid:credits.balance(db,sid)for sid in ids};counts=[]
            for selected in(ids[:1],ids):
                sql=[];db.set_trace_callback(sql.append);value=credits.balances(db,selected);db.set_trace_callback(None)
                self.assertEqual(value,{sid:expected[sid]for sid in selected});counts.append(len(sql))
            self.assertEqual(counts[0],counts[1]);self.assertEqual(expected[ids[0]]['questionsRemaining'],100)
            db.execute('INSERT INTO purchased_credit_native_bindings VALUES(?,?)',(ids[0],'other-store'))
            value=credits.balances(db,ids);self.assertIsNone(value[ids[0]]);self.assertEqual(value[ids[-1]],expected[ids[-1]])
