import asyncio,sqlite3,unittest
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace
import test_practice_unlocks_v2 as fixtures
from backend import platform_api as api,practice_exports as exports,staged_exports as staged,durable_writes as durable,entitlement_reconciliation as reconciliation

class BurstCoordinatorTests(unittest.TestCase):
    def setUp(self):
        fixtures.PracticeUnlockTests.setUp(self)
        self.client.path='/api/v1/practice-exports';self.client.headers['X-CSRF-Token']=self.client.csrf
        with api.connect(self.path) as db:self.ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 15")]
    def prepare(self,key='burst-test-export',kind='sgk',count=3):
        body={'kind':kind,'count':count,'requestKey':key}
        with patch.object(exports,'pool',return_value=self.ids):owner,selection=staged.prepare(self.client,body)
        return body,owner,selection
    def call(self,prepared):
        body,owner,selection=prepared
        def fn(runtime):
            handler=SimpleNamespace(server=runtime,headers=self.client.headers,path=self.client.path)
            return staged.commit(handler,body,owner,selection)
        return fn
    def test_batch_commit_then_review_and_idempotent_replay(self):
        prepared=self.prepare();calls=[self.call(prepared)]*3
        results=durable.execute_calls(self.client.server,calls,budget=10)
        self.assertEqual(len(results),3)
        self.assertTrue(all(ok for ok,_ in results));self.assertEqual(len(set(v for _,v in results)),1)
        result,_=staged.render(self.client,prepared[1],results[0][1]);self.assertEqual(len(result['exam']['questions']),3)
        with api.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM exam_attempts').fetchone()[0],1)
            self.assertEqual(staged.history_revision(db,self.session['student_id']),1)
    def test_concurrent_preparation_detects_new_history_and_preserves_wallet(self):
        fixtures.PracticeUnlockTests.grant(self,'question_advanced',4)
        first=self.prepare('burst-first-export','question_advanced',1);second=self.prepare('burst-second-export','question_advanced',1)
        # This checks two outcomes, not the scheduler's50ms time slice. Slow
        # filesystem fixtures may legitimately leave the second call queued.
        results=durable.execute_calls(self.client.server,[self.call(first),self.call(second)],budget=10)
        self.assertEqual(len(results),2)
        self.assertTrue(results[0][0]);self.assertFalse(results[1][0]);self.assertIsInstance(results[1][1],staged.PreparationChanged)
        self.assertEqual(self.client.call('member-entitlements')['balances']['question_advanced']['remaining'],3)
        fresh=self.prepare('burst-second-export','question_advanced',1)
        self.assertTrue(durable.execute_calls(self.client.server,[self.call(fresh)])[0][0])
    def test_failed_commit_rolls_back_exam_and_debit(self):
        fixtures.PracticeUnlockTests.grant(self,'question_advanced',3);prepared=self.prepare(kind='question_advanced',count=1);real=api.connect
        @contextmanager
        def failed(path,write=False):
            with real(path,write) as db:
                yield db
                if write and not hasattr(path,'connect'):raise sqlite3.OperationalError('Synthetic commit failure')
        with patch.object(api,'connect',failed),self.assertRaises(sqlite3.OperationalError):durable.execute_calls(self.client.server,[self.call(prepared)])
        with api.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM exams WHERE owner_student_id=?',(self.session['student_id'],)).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM entitlement_spends_v1').fetchone()[0],0)
    def test_source_change_and_bad_csrf_never_create_an_exam(self):
        prepared=self.prepare()
        with api.connect(self.path,True) as db:db.execute("UPDATE question_versions SET status='draft' WHERE id=?",(self.ids[0],))
        results=durable.execute_calls(self.client.server,[self.call(prepared)]);self.assertIsInstance(results[0][1],staged.PreparationChanged)
        self.client.headers['X-CSRF-Token']='invalid'
        with self.assertRaises(api.APIError):staged.prepare(self.client,prepared[0])
    def test_wallet_deadline_never_passes_real_grant_expiry(self):
        from backend.entitlement_ledger import grant
        now=api.now();end=api.stamp(now+timedelta(seconds=1))
        with patch.object(api,'now',return_value=now),api.connect(self.path,True) as db:
            grant(db,self.session['student_id'],'exam_general','deadline-test',1,api.stamp(now),end)
            reconciliation.record(db,self.session['student_id'])
            marker=db.execute('SELECT next_due_at FROM entitlement_sync_state_v3 WHERE student_id=?',(self.session['student_id'],)).fetchone()[0]
            self.assertLessEqual(marker,end)
    def test_fair_scheduler_coalesces_same_owner_without_duplicate_sql(self):
        import concurrent.futures
        async def run():
            executor=concurrent.futures.ThreadPoolExecutor(max_workers=1)
            app=SimpleNamespace(runtime=self.client.server,clock_executor=executor,metrics=[]);coordinator=durable.DurableWrites(app);called=[]
            try:
                def fn(runtime):called.append(1);return 7
                values=await asyncio.gather(*(coordinator.submit(fn,'sync',key=('same-owner',1)) for _ in range(20)))
                self.assertEqual(values,[7]*20);self.assertEqual(len(called),1)
            finally:await coordinator.stop();executor.shutdown(wait=True)
        asyncio.run(run())

    def test_savepoint_failure_keeps_other_request_and_no_partial_debit(self):
        fixtures.PracticeUnlockTests.grant(self,'question_advanced',1)
        prepared=self.prepare(kind='question_advanced',count=1)
        def bad(runtime):
            with api.connect(runtime.capacity_writes,True) as db:
                db.execute("UPDATE students SET full_name='Must rollback' WHERE id=?",(self.session['student_id'],))
                raise api.APIError('Synthetic validation error',409)
        results=durable.execute_calls(self.client.server,[bad,self.call(prepared)],budget=10)
        self.assertFalse(results[0][0]);self.assertTrue(results[1][0])
        with api.connect(self.path) as db:
            self.assertNotEqual(db.execute('SELECT full_name FROM students WHERE id=?',(self.session['student_id'],)).fetchone()[0],'Must rollback')
            self.assertEqual(db.execute('SELECT count(*) FROM entitlement_spends_v1').fetchone()[0],1)

    def test_only_one_wallet_unit_is_spent_for_two_different_requests(self):
        fixtures.PracticeUnlockTests.grant(self,'question_advanced',1)
        first=self.prepare('wallet-device-one','question_advanced',1);second=self.prepare('wallet-device-two','question_advanced',1)
        results=durable.execute_calls(self.client.server,[self.call(first),self.call(second)],budget=10)
        self.assertTrue(results[0][0]);self.assertEqual(results[1][1].status,402)
        self.assertEqual(self.client.call('member-entitlements')['balances']['question_advanced']['remaining'],0)

    def test_alias_revision_rejects_stale_selection_and_started_items_stay_immutable(self):
        prepared=self.prepare()
        with api.connect(self.path,True) as db:
            db.execute('INSERT INTO learning_question_tags(source_key,canonical_key,updated_at) VALUES(?,?,?)',('version:'+str(self.ids[0]),'burst-alias',api.stamp()))
        self.assertIsInstance(durable.execute_calls(self.client.server,[self.call(prepared)])[0][1],staged.PreparationChanged)
        fresh=self.prepare('history-item-original');eid=durable.execute_calls(self.client.server,[self.call(fresh)])[0][1]
        with self.assertRaises(sqlite3.IntegrityError),api.connect(self.path,True) as db:
            db.execute('UPDATE exam_items SET question_version_id=? WHERE exam_id=? AND position=1',(self.ids[-1],eid))

    def test_revoked_session_and_freeze_prevent_prepared_write(self):
        prepared=self.prepare()
        with patch('backend.server.website_cutover_frozen',return_value=True):
            self.assertEqual(durable.execute_calls(self.client.server,[self.call(prepared)])[0][1].status,503)
        with api.connect(self.path,True) as db:db.execute("UPDATE auth_sessions SET expires_at='2000-01-01T00:00:00Z'")
        self.assertEqual(durable.execute_calls(self.client.server,[self.call(prepared)])[0][1].status,403)

    def test_worker_maintenance_never_changes_wallet_during_freeze(self):
        from backend.wallet_maintenance import sync_due
        with patch('backend.server.website_cutover_frozen',return_value=True),patch('backend.member_entitlements.sync') as sync:
            sync_due(self.client.server,[self.session['student_id']]);sync.assert_not_called()

    def test_annotation_cache_is_snapshot_bound_and_separates_review(self):
        from backend import question_annotations as annotations
        from backend.practice_bootstrap import reader
        vid=self.ids[0]
        def sample(db,identity,q,submitted=False):
            q['sourceLabel']='before' if db.execute('SELECT status FROM question_versions WHERE id=?',(identity,)).fetchone()[0]=='published' else 'after'
            if submitted:q['summary']='Review only'
        with patch('backend.curriculum_samples.annotate',side_effect=sample) as build,patch('backend.sgk_free_bank.annotate'):
            with reader(self.client) as db:
                cache=annotations.Snapshot(db);first={};cache.apply(vid,first);first['sourceLabel']='Local mutation'
                second={};cache.apply(vid,second);review={};cache.apply(vid,review,True)
                self.assertEqual(second,{'sourceLabel':'before'});self.assertIn('summary',review);self.assertEqual(build.call_count,2)
            with api.connect(self.path,True) as db:db.execute("UPDATE question_versions SET status='draft' WHERE id=?",(vid,))
            with reader(self.client) as db:
                after={};annotations.Snapshot(db).apply(vid,after);self.assertEqual(after,{'sourceLabel':'after'})

    def test_sql_worker_error_envelope_preserves_reprepare_and_capability_errors(self):
        import pickle
        from backend.sql_worker import encode_error,decode_error
        for error in (staged.PreparationChanged(),api.APIError('Changed family',403)):
            error.familyAccessChanged=True
            restored=decode_error(pickle.loads(pickle.dumps(encode_error(error))))
            self.assertEqual(type(restored),type(error));self.assertEqual(restored.status,error.status)
            self.assertTrue(restored.familyAccessChanged)

    def test_real_calendar_boundary_policy_and_expiry_keep_old_financial_formula(self):
        from backend import member_entitlements as wallets,membership_policy as policy
        from datetime import datetime
        sid=self.session['student_id'];start=api.now().replace(day=1,hour=0,minute=0,second=0,microsecond=0)
        end=policy.add_months(start,3)
        with api.connect(self.path,True) as db,patch.object(api,'now',return_value=start):
            db.execute('UPDATE membership_epoch_v1 SET starts_at=?',(api.stamp(start),))
            db.execute('UPDATE accounts SET vip_expires_at=? WHERE id=?',(api.stamp(end),self.session['account_id']))
            wallets.sync(db,sid)
            expected=wallets.snapshot(db,sid,reconcile=False)['balances'];self.assertEqual(expected['question_advanced']['remaining'],100)
            marker=db.execute('SELECT next_due_at FROM entitlement_sync_state_v3 WHERE student_id=?',(sid,)).fetchone()[0]
            self.assertLessEqual(datetime.fromisoformat(marker.replace('Z','+00:00')),policy.add_months(start,1))
        with api.connect(self.path,True) as db,patch.object(api,'now',return_value=policy.add_months(start,1)):
            self.assertTrue(reconciliation.needs_sync(db,sid));wallets.sync(db,sid)
            count=db.execute('SELECT count(*) FROM entitlement_grants_v1').fetchone()[0]
            self.assertEqual(wallets.snapshot(db,sid)['balances']['question_advanced']['remaining'],100)
            db.execute('UPDATE membership_epoch_v1 SET starts_at=starts_at');wallets.sync(db,sid)
            self.assertEqual(db.execute('SELECT count(*) FROM entitlement_grants_v1').fetchone()[0],count)
        with api.connect(self.path,True) as db,patch.object(api,'now',return_value=end):
            wallets.sync(db,sid);self.assertEqual(wallets.snapshot(db,sid)['balances']['question_advanced']['remaining'],0)

if __name__=='__main__':unittest.main()
