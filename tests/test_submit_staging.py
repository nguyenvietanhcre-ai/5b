"""Durable submission stages: no premature ACK or cross-owner review."""
import asyncio,json,sqlite3,threading,time,unittest
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
import test_practice_cursor as fixture
from backend import platform_api as api,practice_submission as submit,durable_writes,capacity_jobs,capacity_worker
from backend.sql_worker import Operation


class SubmitStagingTests(unittest.TestCase):
    setUp=fixture.PracticePersistenceTests.setUp

    def handler(self):
        self.client.headers['X-CSRF-Token']=self.client.csrf
        return self.client

    def scope(self):
        return {'method':'POST','path':'/api/v1/exams/'+self.exam['id']+'/submit',
                'headers':[(k.lower().encode(),v.encode())for k,v in self.handler().headers.items()]+[(b'content-type',b'application/json')],
                'client':('127.0.0.1',1234),'http_version':'1.1'}

    def state(self):
        with api.connect(self.path)as db:
            attempt=db.execute('SELECT id,status,submitted_at FROM exam_attempts WHERE exam_id=?',(self.exam['id'],)).fetchone()
            return tuple(attempt),db.execute('SELECT count(*)FROM exam_answers WHERE attempt_id=?',(attempt['id'],)).fetchone()[0]

    def test_commit_then_full_review_and_submitted_replay_are_idempotent(self):
        h=self.handler();eid=int(self.exam['id']);owner=submit.prepare(h,eid,{'revision':0})
        first=submit.commit(h,eid,owner,{'revision':0});payload,status=submit.render(h,owner,eid)
        self.assertEqual(status,200);self.assertEqual(set(payload),{'exam'});self.assertEqual(len(payload['exam']['questions']),3)
        self.assertTrue(payload['exam']['submittedAt']);self.assertIn('solution',payload['exam']['questions'][0])
        before=self.state();again=submit.issue(h,eid,{'revision':-1})[0]['exam']
        self.assertEqual(again['submittedAt'],payload['exam']['submittedAt']);self.assertEqual(self.state(),before)
        self.assertEqual(first['examId'],eid)

    def test_revision_changed_after_prepare_rejects_before_clock_or_score_write(self):
        h=self.handler();eid=int(self.exam['id']);owner=submit.prepare(h,eid,{'revision':0})
        with api.connect(self.path,True)as db:
            aid=db.execute('SELECT id FROM exam_attempts WHERE exam_id=?',(eid,)).fetchone()[0]
            db.execute('INSERT INTO family_exam_revisions(attempt_id,revision)VALUES(?,1)ON CONFLICT(attempt_id)DO UPDATE SET revision=1',(aid,))
        with self.assertRaises(api.APIError)as error:submit.commit(h,eid,owner,{'revision':0})
        self.assertEqual(error.exception.status,409);self.assertEqual(self.state()[0][1],'in_progress');self.assertEqual(self.state()[1],0)
        submit.commit(h,eid,owner,{'revision':1});self.assertEqual(self.state()[1],3)

    def test_legacy_empty_body_remains_accepted_and_csrf_origin_still_required(self):
        h=self.handler();eid=int(self.exam['id']);h.headers['X-CSRF-Token']='wrong'
        with self.assertRaises(api.APIError)as error:submit.prepare(h,eid,{})
        self.assertEqual(error.exception.status,403)
        h.headers['X-CSRF-Token']=h.csrf;h.headers['Origin']='https://invalid.example'
        with self.assertRaises(api.APIError)as error:submit.prepare(h,eid,{})
        self.assertEqual(error.exception.status,403)
        h.headers['Origin']='http://localhost:8765';self.assertEqual(submit.issue(h,eid,{})[1],200)

    def test_owner_is_rechecked_after_review_snapshot(self):
        h=self.handler();eid=int(self.exam['id']);owner=submit.commit(h,eid)['owner'];real=submit.principal;calls=0
        def changed(handler,db):
            nonlocal calls
            calls+=1
            return real(handler,db)if calls==1 else(None,None)
        with patch.object(submit,'principal',side_effect=changed):
            with self.assertRaises(api.APIError)as error:submit.render(h,owner,eid)
        self.assertEqual(error.exception.status,403);self.assertEqual(self.state()[0][1],'submitted')

    def test_group_savepoint_failure_does_not_lose_other_submission(self):
        h=self.handler();eid=int(self.exam['id']);owner=submit.prepare(h,eid,{})
        bad=Operation('submit',(self.scope(),b'{}',eid,owner,{'revision':99}))
        good=Operation('submit',(self.scope(),b'{}',eid,owner,{}))
        results=durable_writes.execute_calls(h.server,[bad,good],budget=1)
        self.assertEqual([r[0]for r in results],[False,True]);self.assertEqual(results[0][1].status,409)
        self.assertEqual(self.state()[1],3)

    def test_group_commit_failure_does_not_return_ack_or_leave_partial_answers(self):
        h=self.handler();eid=int(self.exam['id']);owner=submit.prepare(h,eid,{});real=api.connect
        @contextmanager
        def fail_commit(path,write=False):
            with real(path,write)as db:
                yield db
                if write and not isinstance(path,__import__('backend.clock_batch',fromlist=['Lease']).Lease):
                    raise sqlite3.OperationalError('simulated commit failure')
        operation=Operation('submit',(self.scope(),b'{}',eid,owner,{}))
        with patch.object(api,'connect',fail_commit):
            with self.assertRaises(sqlite3.OperationalError):durable_writes.execute_calls(h.server,[operation],budget=1)
        self.assertEqual(self.state()[0][1],'in_progress');self.assertEqual(self.state()[1],0)

    def test_async_full_response_uses_readers_and_reports_durable_batch_timing(self):
        async def run():
            executor=ThreadPoolExecutor(max_workers=1)
            app=SimpleNamespace(runtime=self.client.server,metrics=deque(),sql_workers=None,clock_executor=executor,
                submit_slots=asyncio.Semaphore(64),submit_reader_slots=asyncio.Semaphore(8),submit_timing=True)
            app.clocks=durable_writes.DurableWrites(app);seen=[]
            async def process(app,attribute,fn,*args):
                seen.append((attribute,args[2]));return fn(*args)
            try:
                with patch.object(capacity_worker,'_runtime',self.client.server),patch('backend.process_pool_recovery.call',side_effect=process):
                    status,headers,raw=await capacity_jobs.submission(app,self.scope(),b'{"revision":0}')
                self.assertEqual(status,200);self.assertEqual([a[1]for a in seen],['prepare','render'])
                body=json.loads(raw);self.assertTrue(body['exam']['submittedAt']);self.assertEqual(len(body['exam']['questions']),3)
                values=dict(headers);timing=values[b'server-timing'].decode()
                self.assertIn('batch-commit;dur=',timing);self.assertIn('writer-queue;dur=',timing)
                self.assertIn('batch-gather;dur=',timing)
                self.assertIn('submit-render-worker;dur=',timing);self.assertIn('submit-render-cpu;dur=',timing)
                self.assertIn('submit-render-dispatch;dur=',timing)
                self.assertNotIn('_worker_timing',body)
                self.assertNotIn('owner',timing);self.assertNotIn('csrf',timing)
                self.assertEqual(self.state()[1],3)
            finally:
                await app.clocks.stop();executor.shutdown(wait=True)
        asyncio.run(run())

    def test_freeze_rejects_before_any_submission(self):
        with patch('backend.server.website_cutover_frozen',return_value=True):
            with self.assertRaises(api.APIError)as error:submit.commit(self.handler(),int(self.exam['id']))
        self.assertEqual(error.exception.status,503);self.assertEqual(self.state()[1],0)

    def test_async_ack_waits_until_outer_group_commit(self):
        async def run():
            executor=ThreadPoolExecutor(max_workers=1);entered=threading.Event();release=threading.Event();real=api.connect
            app=SimpleNamespace(runtime=self.client.server,metrics=deque(),sql_workers=None,clock_executor=executor)
            writes=durable_writes.DurableWrites(app);h=self.handler();eid=int(self.exam['id']);owner=submit.prepare(h,eid,{})
            @contextmanager
            def hold_outer(path,write=False):
                with real(path,write)as db:
                    yield db
                    if write and not isinstance(path,__import__('backend.clock_batch',fromlist=['Lease']).Lease):
                        entered.set()
                        if not release.wait(5):raise RuntimeError('Test commit gate timed out')
            try:
                with patch.object(api,'connect',hold_outer):
                    future=asyncio.create_task(writes.submit(Operation('submit',(self.scope(),b'{}',eid,owner,{})),'submit'))
                    self.assertTrue(await asyncio.to_thread(entered.wait,3));self.assertFalse(future.done())
                    self.assertEqual(self.state()[0][1],'in_progress');self.assertEqual(self.state()[1],0)
                    release.set();result=await future
                self.assertEqual(result['examId'],eid);self.assertEqual(self.state()[1],3)
            finally:
                release.set();await writes.stop();executor.shutdown(wait=True)
        asyncio.run(run())

    def test_submit_lane_is_bounded_and_waiting_clock_has_priority(self):
        app=SimpleNamespace();writes=durable_writes.DurableWrites(app);now=time.perf_counter()
        self.assertLessEqual(writes.submit_limit,32);self.assertLessEqual(writes.submit_budget,.05)
        self.assertLessEqual(writes.submit_gather,.01)
        writes.queues['submit'].append((None,None,now,None))
        writes.queues['clock'].append((None,None,now-.2,None))
        writes.turn=1
        self.assertEqual(writes.choose(),'clock')
        writes.queues['clock'].clear();self.assertEqual(writes.choose(),'submit')


if __name__=='__main__':unittest.main()
