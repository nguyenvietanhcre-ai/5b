import asyncio
import io
import json
import os
import sqlite3
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend import sql_metrics as m


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.collector = m.Collector(True)
        self.patch = patch.object(m,'NATIVE',self.collector)
        self.patch.start(); self.addCleanup(self.patch.stop)

    def item(self,label='http.exam'): return self.collector.snapshot()['series'][label]

    def test_native_sql_and_fetch_units_without_extra_sql(self):
        db=m.connect(':memory:'); self.addCleanup(db.close)
        trace=[]; db.set_trace_callback(trace.append)
        with m.scope(self.collector,'http.exam'):
            db.execute('CREATE TABLE q(n UNIQUE)')
            db.executemany('INSERT INTO q VALUES(?)',[(1,),(2,),(3,)])
            self.assertEqual(db.execute('SELECT n FROM q ORDER BY n').fetchall(),[(1,),(2,),(3,)])
            cursor=db.execute('SELECT n FROM q ORDER BY n')
            self.assertEqual(cursor.fetchone(),(1,)); self.assertEqual(cursor.fetchmany(1),[(2,)])
            self.assertEqual(list(cursor),[(3,)])
        data=self.item(); self.assertEqual(data['execAttempts'],4)
        self.assertEqual(data['fetchedRows'],6); self.assertEqual(data['logicalChanges'],3)
        self.assertNotIn('rowsRead',data); self.assertEqual(data['scopes'],1)
        self.assertEqual(len(trace),7) # CREATE, implicit BEGIN, 3 INSERTs, 2 SELECTs
        self.assertNotIn('billed',self.collector.snapshot()['units'].split(';')[0])

    def test_native_errors_rollback_trigger_changes_and_script(self):
        db=m.connect(':memory:'); self.addCleanup(db.close)
        with m.scope(self.collector,'http.exam'):
            db.executescript('CREATE TABLE a(n UNIQUE); CREATE TABLE b(n); CREATE TRIGGER t AFTER INSERT ON a BEGIN INSERT INTO b VALUES(new.n); END;')
            db.execute('INSERT INTO a VALUES(1)')
            with self.assertRaises(sqlite3.IntegrityError):db.execute('INSERT INTO a VALUES(1)')
            db.rollback()
            self.assertEqual(db.execute('SELECT count(*) FROM b').fetchone()[0],0)
        self.assertEqual(self.item()['execAttempts'],4)
        self.assertEqual(self.item()['logicalChanges'],2) # observed work, not committed rows
        self.assertEqual(self.item()['execErrors'],1)

    def test_native_disabled_and_custom_factory_unchanged(self):
        self.collector.enabled=False
        db=m.connect(':memory:'); self.addCleanup(db.close)
        self.assertIs(type(db),sqlite3.Connection)
        self.collector.enabled=True
        db2=m.connect(':memory:',factory=sqlite3.Connection); self.addCleanup(db2.close)
        self.assertIs(type(db2),sqlite3.Connection)

    def test_explicit_cursor_factory_arguments_keep_sqlite_errors(self):
        db=m.connect(':memory:');self.addCleanup(db.close)
        with self.assertRaises(TypeError):db.cursor(factory=None)
        with self.assertRaises(TypeError):db.cursor(False)
        self.assertIs(type(db.cursor(sqlite3.Cursor)),sqlite3.Cursor)
        self.assertIsInstance(db.cursor(),m.NativeCursor)

    def test_privacy_allowlist_caps_and_snapshot_copy(self):
        secret='private-email@example.test-TOKEN-answer-42'
        for i in range(1000):
            with m.scope(self.collector,m.route('/api/v1/exams/'+secret+str(i)+'?token='+secret)):
                m.memo(True)
        self.assertNotIn(secret,json.dumps(self.collector.snapshot()))
        self.assertEqual(len(self.collector.series),1)
        snap=self.collector.snapshot();snap['series']['http.exam']['latencyBuckets'][0]=9999
        self.assertNotEqual(self.item()['latencyBuckets'][0],9999)
        self.assertLess(len(json.dumps(self.collector.snapshot()).encode()),65536)
        c=m.Collector(True,limit=1);c.add('http.exam',execAttempts=1);c.add('http.arena',execAttempts=1)
        self.assertEqual(c.snapshot()['dropped'],1);self.assertEqual(len(c.series),1)

    def test_scope_nested_exclusive_exception_reset_and_threads(self):
        with m.scope(self.collector,'http.exam'):
            m.memo(True)
            with m.scope(self.collector,'job.history'):m.memo(False)
            self.assertEqual(m.CURRENT.get()[1],'http.exam')
        self.assertIsNone(m.CURRENT.get())
        with self.assertRaises(ValueError):
            with m.scope(self.collector,'http.exam'):raise ValueError('private')
        self.assertIsNone(m.CURRENT.get());self.assertEqual(self.item()['failedScopes'],1)
        def run(label):
            with m.scope(self.collector,label):
                for _ in range(100):m.memo(True)
        threads=[threading.Thread(target=run,args=(label,)) for label in ('http.arena','http.family')]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(self.item('http.arena')['memoHits'],100)
        self.assertEqual(self.item('http.family')['memoHits'],100)

    def test_async_context_isolation(self):
        async def work(label):
            with m.scope(self.collector,label):
                await asyncio.sleep(0)
                m.memo(True)
        async def run():await asyncio.gather(work('http.exam'),work('http.arena'))
        asyncio.run(run());self.assertEqual(self.item()['memoHits'],1)
        self.assertEqual(self.item('http.arena')['memoHits'],1);self.assertIsNone(m.CURRENT.get())

    def test_collector_failure_does_not_retry_or_change_business(self):
        db=m.connect(':memory:'); self.addCleanup(db.close)
        with patch.object(self.collector,'add',side_effect=RuntimeError('collector broke')):
            with m.scope(self.collector,'http.exam'):
                db.execute('CREATE TABLE x(n)');db.execute('INSERT INTO x VALUES(1)');db.commit()
                self.assertEqual(db.execute('SELECT n FROM x').fetchall(),[(1,)])

    def test_memo_hits_do_not_execute_sql(self):
        from backend.read_memo import ReadMemo
        db=m.connect(':memory:'); self.addCleanup(db.close)
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        with m.scope(self.collector,'http.exam'):
            memo=ReadMemo(db)
            self.assertEqual(memo.execute('SELECT 42').fetchall(),[(42,)])
            self.assertEqual(memo.execute('SELECT 42').fetchall(),[(42,)])
        self.assertEqual(self.item()['memoHits'],1);self.assertEqual(self.item()['memoMisses'],1)
        self.assertEqual(self.item()['execAttempts'],2) # guard PRAGMA and SELECT

    def test_native_operator_export_has_zero_sql_even_unauthorized(self):
        from backend.server import Handler
        class Probe:
            path='/__ops/sql-metrics'
            headers={}
            def json_response(self,status,body):self.result=status,body
            def visibility_gate(self):raise AssertionError('SQL visibility check must not run')
        p=Probe()
        with patch.dict(os.environ,{'MAM_TOAN_SQL_METRICS_TOKEN':'x'*40}):
            Handler.do_GET(p);self.assertEqual(p.result[0],404)
            p.headers={'Authorization':'Bearer '+'x'*40};Handler.do_GET(p)
            self.assertEqual(p.result[0],200)
        self.assertEqual(self.item('ops.metrics')['execAttempts'],0)
