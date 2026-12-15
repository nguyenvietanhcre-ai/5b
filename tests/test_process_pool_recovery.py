import asyncio,concurrent.futures,unittest
from concurrent.futures.process import BrokenProcessPool
from types import SimpleNamespace
from unittest.mock import patch
from backend import process_pool_recovery as pools,platform_api as api

class FailedPool:
    def __init__(self):self.closed=False
    def submit(self,fn,*args):
        future=concurrent.futures.Future();future.set_exception(BrokenProcessPool('Injected worker loss'));return future
    def shutdown(self,**kwargs):self.closed=True

class ProcessRecoveryTests(unittest.TestCase):
    def app(self,attribute):
        return SimpleNamespace(**{attribute:FailedPool()},read_process_count=3,process_closing=False,process_locks={attribute:asyncio.Lock()},metrics=[])
    def test_concurrent_worker_failures_replace_once_and_never_replay_uncertain_writes(self):
        async def run():
            app=self.app('sql_workers');old=app.sql_workers;created=[];executed=[]
            # Every concurrent request must reach the failed pool before it is
            # replaced. Immediate failures race with task scheduling on 3.13.
            pending=[]
            def fail_together(fn,*args):
                future=concurrent.futures.Future();pending.append(future)
                if len(pending)==20:
                    for item in pending:item.set_exception(BrokenProcessPool('Injected shared worker loss'))
                return future
            old.submit=fail_together
            def factory(*args):
                pool=concurrent.futures.ThreadPoolExecutor(max_workers=1);created.append(pool);return pool
            def operation():executed.append(1);return 42
            try:
                with patch.object(pools,'create',side_effect=factory):
                    results=await asyncio.gather(*(pools.call(app,'sql_workers',operation) for _ in range(20)),return_exceptions=True)
                self.assertTrue(all(isinstance(r,api.APIError) and r.status==503 for r in results));self.assertEqual(len(created),1);self.assertEqual(executed,[]);self.assertTrue(old.closed)
                self.assertEqual(await pools.call(app,'sql_workers',operation),42);self.assertEqual(executed,[1])
            finally:
                for pool in created:pool.shutdown(wait=True)
        asyncio.run(run())
    def test_read_pool_replacement_is_ready_before_next_authenticated_read(self):
        async def run():
            app=self.app('bootstrap_workers');replacement=concurrent.futures.ThreadPoolExecutor(max_workers=3)
            try:
                with patch.object(pools,'create',return_value=replacement),self.assertRaises(api.APIError):await pools.call(app,'bootstrap_workers',lambda:'private-data')
                self.assertIs(app.bootstrap_workers,replacement);self.assertEqual(await pools.call(app,'bootstrap_workers',lambda:'fresh-read'),'fresh-read')
            finally:replacement.shutdown(wait=True)
        asyncio.run(run())
    def test_shutdown_does_not_spawn_another_pool(self):
        async def run():
            app=self.app('sql_workers');app.process_closing=True
            with patch.object(pools,'create') as create,self.assertRaises(api.APIError):await pools.call(app,'sql_workers',lambda:1)
            create.assert_not_called()
        asyncio.run(run())

if __name__=='__main__':unittest.main()
