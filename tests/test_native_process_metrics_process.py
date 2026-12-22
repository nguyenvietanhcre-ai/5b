"""Real spawn/IPC and uncertain-write recovery, entirely synthetic SQLite."""
import asyncio,concurrent.futures,json,multiprocessing,os,sqlite3,tempfile,unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import process_pool_recovery as recovery
from backend.native_process_metrics import Registry,WorkerResult
from backend.sql_metrics import Collector

_barrier=None
def barrier_init(barrier):
    global _barrier
    _barrier=barrier

def read_rows(path):
    from backend.sql_metrics import NATIVE,connect,scope
    if _barrier is not None:_barrier.wait(timeout=15)
    with scope(NATIVE,'http.exam'):
        db=connect(path)
        try:
            rows=[r[0]for r in db.execute('SELECT n FROM qa ORDER BY n').fetchall()]
            count=db.execute('SELECT count(*)FROM qa').fetchone()[0]
        finally:db.close()
    return {'rows':rows,'count':count,'resultOnly':'synthetic-private-value'}

def commit_then_die(path):
    db=sqlite3.connect(path)
    db.execute('INSERT INTO commits VALUES(1)');db.commit();db.close()
    os._exit(17)

def committed_count(path):
    from backend.sql_metrics import connect
    db=connect(path)
    try:return db.execute('SELECT count(*)FROM commits').fetchone()[0]
    finally:db.close()

def plain_value(value):return value

class ProcessContracts(unittest.IsolatedAsyncioTestCase):
    def temporary(self):
        base=Path(__file__).resolve().parents[1]/'work';base.mkdir(exist_ok=True)
        tmp=tempfile.TemporaryDirectory(prefix='native-process-metrics-',dir=base)
        self.assertTrue(Path(tmp.name).resolve().is_relative_to(base.resolve()));return tmp

    async def test_two_spawned_readers_replace_cumulative_and_keep_results_private(self):
        with self.temporary()as folder,patch.dict(os.environ,{'MAM_TOAN_SQL_METRICS':'1'}):
            path=str(Path(folder)/'fake.sqlite3');db=sqlite3.connect(path)
            db.execute('CREATE TABLE qa(n INTEGER)');db.executemany('INSERT INTO qa VALUES(?)',[(3,),(5,)]);db.commit();db.close()
            context=multiprocessing.get_context('spawn');barrier=context.Barrier(2)
            pool=concurrent.futures.ProcessPoolExecutor(max_workers=2,mp_context=context,initializer=barrier_init,initargs=(barrier,))
            registry=Registry({'bootstrap_workers':2});app=SimpleNamespace(runtime=SimpleNamespace(sql_metrics_registry=registry))
            try:
                for _ in range(2):
                    results=await asyncio.gather(*(recovery.observed(app,'bootstrap_workers',pool,read_rows,(path,))for _ in range(2)))
                    self.assertTrue(all(r=={'rows':[3,5],'count':2,'resultOnly':'synthetic-private-value'}for r in results))
                snap=registry.snapshot(Collector(True).snapshot())
                self.assertEqual(snap['series']['http.exam']['execAttempts'],8)
                self.assertEqual(snap['series']['http.exam']['fetchedRows'],12)
                self.assertEqual(snap['processCoverage']['seenCurrentGeneration']['bootstrap_workers'],2)
                self.assertEqual(snap['processAccounting'],'observed-at-last-completion')
                self.assertNotIn('synthetic-private-value',json.dumps(snap));self.assertNotIn(path,json.dumps(snap))
            finally:await asyncio.to_thread(pool.shutdown,wait=True,cancel_futures=True)

    async def test_commit_before_worker_death_not_replayed_and_generation_recovers(self):
        from backend import platform_api as api
        with self.temporary()as folder,patch.dict(os.environ,{'MAM_TOAN_SQL_METRICS':'1'}):
            path=str(Path(folder)/'fake.sqlite3');db=sqlite3.connect(path);db.execute('CREATE TABLE commits(n INTEGER)');db.commit();db.close()
            context=multiprocessing.get_context('spawn')
            old=concurrent.futures.ProcessPoolExecutor(max_workers=1,mp_context=context)
            new=concurrent.futures.ProcessPoolExecutor(max_workers=1,mp_context=context)
            registry=Registry({'bootstrap_workers':1})
            app=SimpleNamespace(runtime=SimpleNamespace(sql_metrics_registry=registry),bootstrap_workers=old,process_closing=False,process_locks={'bootstrap_workers':asyncio.Lock()},read_process_count=1,metrics=deque())
            try:
                with patch.object(recovery,'create',return_value=new)as create:
                    with self.assertRaises(api.APIError)as caught:await recovery.call(app,'bootstrap_workers',commit_then_die,path)
                    self.assertEqual(caught.exception.status,503);create.assert_called_once()
                self.assertIs(app.bootstrap_workers,new)
                self.assertEqual(await recovery.call(app,'bootstrap_workers',committed_count,path),1)
                db=sqlite3.connect(path)
                try:self.assertEqual(db.execute('SELECT count(*)FROM commits').fetchone()[0],1)
                finally:db.close()
                snap=registry.snapshot(Collector(True).snapshot())
                self.assertEqual(snap['processCoverage']['generations']['bootstrap_workers'],1)
                self.assertGreater(snap['processCoverage']['observationLoss'],0)
                self.assertEqual(snap['processAccounting'],'lower-bound')
            finally:
                await asyncio.to_thread(old.shutdown,wait=True,cancel_futures=True)
                await asyncio.to_thread(new.shutdown,wait=True,cancel_futures=True)

    async def test_off_path_returns_original_result_without_envelope(self):
        pool=concurrent.futures.ThreadPoolExecutor(max_workers=1)
        value={'bytes':b'\x00\xff','integer':2**63-1,'none':None}
        try:
            result=await recovery.observed(SimpleNamespace(runtime=SimpleNamespace()),'bootstrap_workers',pool,plain_value,(value,))
            self.assertIs(result,value);self.assertNotIsInstance(result,WorkerResult)
        finally:pool.shutdown(wait=True)

if __name__=='__main__':unittest.main(verbosity=2)
