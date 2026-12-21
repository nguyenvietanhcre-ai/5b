"""SDK cache, lower-bound, epoch and failure contracts without private inputs."""
import gc
import json
import sys
import unittest
import weakref
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
from backend.sql_metrics import scope
from sql_meter import CloudCollector, MeterSql
from test_sql_meter import Cursor, Sql


class CachedCursor(Cursor):
    """Model SDK1.9.6 caching scalar properties, methods remain live."""
    def __init__(self):
        super().__init__()
        self.actual_read=0
    def next(self):
        result=super().next()
        self.actual_read=self.i
        self.rowsRead=0
        return result
    def __iter__(self):
        while self.i<3:
            yield self.next().value


class LiveTests(unittest.TestCase):
    def make(self, cursor=None):
        c=CloudCollector()
        c.counter_reader=lambda cur:(getattr(cur,'actual_read',cur.rowsRead),cur.rowsWritten)
        c.configure(enabled=True,live_cursor=True)
        raw=Sql()
        if cursor is not None:
            def execute(*args):
                raw.calls+=1
                raw.cursor=cursor
                return cursor
            raw.exec=execute
        return c,raw,MeterSql(raw,c)

    def test_sdk_cached_scalar_reproduces_legacy_and_live_fixes_it(self):
        for live,expected in ((False,0),(True,3)):
            c,raw,sql=self.make(CachedCursor())
            c.configure(enabled=True,live_cursor=live)
            with scope(c,'http.exam'):self.assertEqual(len(sql.exec('synthetic').toArray()),3)
            self.assertEqual(c.snapshot()['series']['http.exam']['rowsRead'],expected)
            self.assertEqual(raw.calls,1)
            self.assertEqual(c.snapshot()['rowAccounting'],'observed-complete' if live else 'unreliable')

    def test_late_epoch_cursor_does_not_change_new_window(self):
        c,raw,sql=self.make()
        with scope(c,'http.exam'):old=sql.exec('x');old.next()
        generation=c.epoch
        c.configure(enabled=True,live_cursor=False)
        c.configure(enabled=True,live_cursor=True)
        self.assertGreater(c.epoch,generation)
        before=c.snapshot()
        self.assertEqual(len(old.toArray()),2)
        self.assertEqual(c.snapshot(),before)

    def test_partial_abandoned_and_generator_close_are_not_consume_errors(self):
        c,raw,sql=self.make()
        with scope(c,'http.exam'):
            cur=sql.exec('x');it=iter(cur);next(it);it.close()
        data=c.snapshot()
        self.assertEqual(data['series']['http.exam']['consumeErrors'],0)
        self.assertEqual(data['series']['http.exam']['partialCursors'],1)
        self.assertEqual(data['series']['http.exam']['rowsRead'],1)
        self.assertEqual(data['rowAccounting'],'lower-bound')

    def test_bad_counter_keeps_observed_lower_bound_and_no_reexec(self):
        for bad in (-1,None,True,0.5,float('inf'),9007199254740992):
            c,raw,sql=self.make()
            with scope(c,'http.exam'):
                cur=sql.exec('x');cur.next()
                c.counter_reader=lambda ignored:(bad,0)
                cur.reader=c.counter_reader
                self.assertEqual(len(cur.toArray()),2)
                cur.sample(True)
            row=c.snapshot()['series']['http.exam']
            self.assertEqual(row['unknownRows'],1)
            self.assertEqual(row['rowsRead'],1)
            self.assertEqual(row['partialCursors'],0)
            self.assertEqual(raw.calls,1)

    def test_getter_and_collector_failure_preserve_business_result(self):
        c,raw,sql=self.make()
        def fail(*args,**kwargs):raise RuntimeError('synthetic fault')
        c.counter_reader=fail
        with scope(c,'http.exam'):self.assertEqual(len(sql.exec('x').toArray()),3)
        self.assertEqual(raw.calls,1)
        self.assertEqual(c.snapshot()['series']['http.exam']['unknownRows'],1)
        c.add=fail
        self.assertEqual(len(sql.exec('x').toArray()),3)
        self.assertEqual(raw.calls,2)

    def test_two_collectors_nested_scope_and_late_consumption(self):
        a,_,sql_a=self.make();b,_,sql_b=self.make()
        with scope(a,'http.exam'):
            cur=sql_a.exec('x')
            with scope(a,'job.history'):sql_a.exec('x').toArray()
            sql_b.exec('x').toArray()
        cur.toArray()
        av=a.snapshot()['series'];bv=b.snapshot()['series']
        self.assertEqual(av['http.exam']['rowsRead'],3)
        self.assertEqual(av['job.history']['rowsRead'],3)
        self.assertEqual(bv['unscoped']['rowsRead'],3)

    def test_disabled_identity_and_export_bounds_privacy(self):
        c,raw,sql=self.make()
        c.configure(enabled=False,live_cursor=True)
        original=sql.exec('synthetic-private-sql','synthetic-secret-token')
        self.assertIs(original,raw.cursor)
        c.configure(enabled=True,live_cursor=True)
        with scope(c,'http.staff'):sql.exec('synthetic-private-sql','synthetic-secret-token').toArray()
        data=json.dumps(c.snapshot())
        self.assertNotIn('synthetic',data)
        self.assertLessEqual(len(data.encode()),65536)
        self.assertEqual(c.snapshot()['series']['http.staff']['execAttempts'],1)

    def test_metrics_disabled_does_not_load_javascript_accessor(self):
        c=CloudCollector()
        c.configure(enabled=False,live_cursor=True)
        c.prepare_reader()
        self.assertFalse(c._reader_ready)

    def test_collector_does_not_keep_cursor_alive(self):
        c,raw,sql=self.make()
        cur=sql.exec('x');ref=weakref.ref(cur)
        del cur
        gc.collect()
        self.assertIsNone(ref())

    def test_decreasing_counter_is_unknown_without_negative_delta(self):
        c,raw,sql=self.make()
        with scope(c,'http.exam'):
            cur=sql.exec('x');cur.next()
            cur.reader=lambda ignored:(0,0)
            cur.toArray()
        row=c.snapshot()['series']['http.exam']
        self.assertEqual(row['rowsRead'],1)
        self.assertEqual(row['unknownRows'],1)

if __name__=='__main__':unittest.main()
