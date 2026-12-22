"""Optional-reader dispatch, failure and epoch contracts; generated data only."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import sql_meter as meter
from backend.sql_metrics import scope
from test_sql_meter import Cursor, Sql


class Binding:
    def __init__(self, target): self.target = target
    def __getattr__(self, name): return getattr(self.target, name)


class Ledger:
    def __init__(self): self.reset(0)
    def reset(self, epoch): self.epoch, self.rows = epoch, {}
    def add(self, label, **counts):
        row = self.rows.setdefault(label, dict.fromkeys(('rowsRead','rowsWritten','partialCursors','unknownRows','consumeErrors'), 0))
        for name, value in counts.items(): row[name] = row.get(name, 0) + value
    def snapshot(self):
        return {'loss':False, 'dropped':0, 'series':{key:dict(row) for key,row in self.rows.items()}}


class Module:
    def __init__(self): self.builds = 0; self.bad_method = False; self.binds = 0; self.no_binding = False
    def createLedger(self, *args): return Ledger()
    def createBulkSqlBridge(self, native, ledger):
        self.builds += 1
        if self.bad_method: return SimpleNamespace(execRawScoped='not-callable')
        def invoke(label, *args):
            try: cursor = native.exec(*args)
            except Exception:
                if ledger: ledger.add(label, fastExecErrors=1, unknownRows=1)
                raise
            try: rows = cursor.raw().toArray()
            except Exception:
                if ledger: ledger.add(label, consumeErrors=1, partialCursors=1, rowsRead=cursor.rowsRead, rowsWritten=cursor.rowsWritten)
                raise
            if ledger: ledger.add(label, rowsRead=cursor.rowsRead, rowsWritten=cursor.rowsWritten)
            return [cursor.columnNames, rows]
        def bind(label):
            self.binds += 1
            return SimpleNamespace(execRaw=lambda *args:invoke(label,*args))
        return SimpleNamespace(execRawScoped=invoke,forLabel=None if self.no_binding else bind)


class EagerMeterTests(unittest.TestCase):
    def setUp(self):
        self.raw, self.module = Sql(), Module()
        self.events = []
        def load(name): self.events.append('module'); return self.module
        workers = SimpleNamespace(import_from_javascript=load,
                                  python_to_rpc=lambda value:value.target if isinstance(value, Binding) else value,
                                  python_from_rpc=lambda value:value)
        self.patches = [patch.dict(sys.modules, {'workers':workers}), patch.object(meter, '_JS_MODULE', None)]
        for item in self.patches: item.start(); self.addCleanup(item.stop)
        self.c = meter.CloudCollector()
        self.c.configure(enabled=True, live_cursor=True)
        self.c.prepare_reader(force_module=True)
        self.sql = meter.MeterSql(Binding(self.raw), self.c)

    def data(self): return self.c.snapshot()['series']['http.exam']

    def test_complete_dispatch_preserves_arguments_values_and_single_execution(self):
        with scope(self.c, 'http.exam'):
            value = self.sql.materialize('original SQL', 'original bind')
        self.assertEqual(value, (['n'], [[1],[2],[3]]))
        self.assertEqual(self.raw.calls, 1)
        self.assertEqual(self.data()['execAttempts'], 1)
        self.assertEqual(self.data()['rowsRead'], 3)
        self.assertEqual(self.data()['partialCursors'], 0)

    def test_disabled_bulk_reader_has_no_collector_updates(self):
        self.c.configure(enabled=False, live_cursor=True)
        self.assertEqual(self.sql.materialize('x'), (['n'], [[1],[2],[3]]))
        self.assertEqual(self.raw.calls, 1)
        self.assertEqual(self.c.series, {})

    def test_missing_or_noncallable_reader_falls_back_before_sql_on_every_retry(self):
        self.module.bad_method = True
        for index in range(2):
            self.assertIsNone(self.sql.materialize('x'))
            self.assertEqual(self.raw.calls, index)
            with scope(self.c, 'http.exam'):
                self.assertEqual(self.sql.exec('x').toArray(), [{'n':1},{'n':2},{'n':3}])
            self.assertEqual(self.raw.calls, index + 1)
        self.assertTrue(self.c.observation_loss)

    def test_sql_error_is_counted_once_and_repeated_snapshots_do_not_add_again(self):
        with scope(self.c, 'http.exam'):
            with self.assertRaisesRegex(ValueError, 'sensitive SQL'): self.sql.materialize('fail')
        self.assertEqual(self.raw.calls, 1)
        self.assertEqual(self.data()['execAttempts'], 1)
        self.assertEqual(self.data()['execErrors'], 1)
        self.assertEqual(self.data()['consumeErrors'], 0)
        self.assertEqual(self.data()['execErrors'], 1)

    def test_consume_error_keeps_identity_and_never_replays_statement(self):
        original = ValueError('original consume error')
        raw = self.raw
        def execute(*args):
            raw.calls += 1
            cursor = Cursor(); cursor.rowsRead = 1
            def fail(): raise original
            cursor.raw = lambda:SimpleNamespace(toArray=fail)
            return cursor
        self.raw.exec = execute
        try:
            with scope(self.c, 'http.exam'): self.sql.materialize('x')
        except ValueError as caught: self.assertIs(caught, original)
        else: self.fail('Original consume error swallowed')
        self.assertEqual(self.raw.calls, 1)
        self.assertEqual(self.data()['execErrors'], 0)
        self.assertEqual(self.data()['consumeErrors'], 1)
        self.assertEqual(self.data()['partialCursors'], 1)

    def test_cache_rebuilds_after_epoch_or_observer_mode_changes(self):
        for unused in range(2):
            with scope(self.c, 'http.exam'): self.sql.materialize('x')
        self.assertEqual(self.module.builds, 1)
        self.c.configure(enabled=False, live_cursor=True); self.c.configure(enabled=True, live_cursor=True)
        with scope(self.c, 'http.exam'): self.sql.materialize('x')
        self.assertEqual(self.module.builds, 2)
        self.c.configure(enabled=False, live_cursor=True); self.sql.materialize('x')
        self.assertEqual(self.module.builds, 3)
        self.assertEqual(self.raw.calls, 4)

    def test_bound_categories_resolve_once_each_and_clear_on_epoch(self):
        for label in ('http.exam','http.family','http.exam'):
            with scope(self.c,label):self.sql.materialize('x')
        self.assertEqual(self.module.binds,2);self.assertEqual(len(self.sql.materialized_bindings),2)
        self.c.configure(enabled=False,live_cursor=True);self.c.configure(enabled=True,live_cursor=True)
        with scope(self.c,'http.exam'):self.sql.materialize('x')
        self.assertEqual(self.module.binds,3);self.assertEqual(set(self.sql.materialized_bindings),{'http.exam'})
        self.assertEqual(self.raw.calls,4)

    def test_missing_optional_binding_falls_back_before_single_dispatch(self):
        self.module.no_binding=True
        with scope(self.c,'http.exam'):self.sql.materialize('x')
        self.assertEqual(self.raw.calls,1);self.assertEqual(self.module.binds,0)
        self.assertEqual(self.data()['execAttempts'],1);self.assertFalse(self.c.observation_loss)

    def test_unknown_context_label_is_not_retained_in_bound_cache(self):
        from backend.sql_metrics import CURRENT
        token=CURRENT.set((self.c,'synthetic-private-identity'))
        try:self.sql.materialize('x')
        finally:CURRENT.reset(token)
        self.assertEqual(set(self.sql.materialized_bindings),{'unscoped'})
        self.assertNotIn('synthetic-private-identity',str(self.c.snapshot()))

    def test_unavailable_module_never_imports_or_executes_inside_reader(self):
        with patch.object(meter, '_JS_MODULE', None):
            before = list(self.events)
            self.assertIsNone(self.sql.materialize('x'))
            self.assertEqual(self.events, before)
            self.assertEqual(self.raw.calls, 0)
            self.c.prepare_reader(force_module=True)
            self.assertEqual(len(self.events), len(before) + 1)
            with scope(self.c, 'http.exam'): self.sql.materialize('x')
        self.assertEqual(self.raw.calls, 1)

    def test_missing_row_observation_is_lower_bound_even_when_no_error_was_reported(self):
        self.c.add('http.exam', execAttempts=1)
        snapshot = self.c.snapshot()
        self.assertTrue(snapshot['observationLoss'])
        self.assertEqual(snapshot['rowAccounting'], 'lower-bound')


if __name__ == '__main__':
    unittest.main()
