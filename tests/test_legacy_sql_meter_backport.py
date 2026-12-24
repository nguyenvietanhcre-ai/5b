"""Frozen-business boundaries and optional full-reader safety contracts."""
import ast
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import backport_sql_meter as backport

WORKER = '''from sqlite_storage import StorageDatabase
class SchoolBackend:
    def __init__(self, ctx, env):
        self.database = StorageDatabase(ctx.storage, self.arena)
    async def alarm(self):
        return await self.business_alarm()
    async def fetch(self, request):
        return await self.business_request(request)
class Default:
    async def fetch(self, request):
        return await self.edge_request(request)
'''
ADAPTER = '''from pathlib import Path
class StorageDatabase:
    def __init__(self, storage, arena=None):
        self.storage, self.arena = storage, arena
        self.marker = 'existing-constructor-body'
class Connection:
    def __init__(self, database):
        self.database = database
    def read(self, sql, values=()):
        if True:
            cursor = self.database.storage.sql.exec(sql, *values)
            names = list(cursor.columnNames)
            rows = list(cursor.raw())
        return names,rows
'''


def namespace():
    module = types.ModuleType('sql_meter')
    module.CloudCollector = lambda:types.SimpleNamespace(enabled=False)
    module.wrap = lambda original, collector:original
    result = {}
    with patch.dict(sys.modules, {'sql_meter':module}):
        exec(compile(backport.transform_adapter(ADAPTER), '<synthetic-adapter>', 'exec'), result)
    return result


class LegacyBackportTests(unittest.TestCase):
    def test_existing_business_bodies_and_edge_router_are_unchanged(self):
        old,new = ast.parse(WORKER),ast.parse(backport.transform_worker(WORKER))
        classes = lambda tree:{n.name:n for n in tree.body if isinstance(n,ast.ClassDef)}
        a,b = classes(old),classes(new)
        self.assertEqual(ast.dump(a['Default']),ast.dump(b['Default']))
        methods = lambda cls:{n.name:n for n in cls.body if isinstance(n,ast.AsyncFunctionDef)}
        before,after = methods(a['SchoolBackend']),methods(b['SchoolBackend'])
        for name in ('fetch','alarm'):
            self.assertEqual(ast.dump(ast.Module(body=before[name].body,type_ignores=[])),
                             ast.dump(ast.Module(body=after['_unmetered_'+name].body,type_ignores=[])))

    def test_constructor_is_transparent_and_default_reader_is_off(self):
        class Storage:
            @property
            def sql(self): raise AssertionError('Constructor executed SQL')
        storage,arena = Storage(),object()
        result = namespace()['StorageDatabase'](storage,arena)
        self.assertIs(result.storage,storage); self.assertIs(result.arena,arena)
        self.assertFalse(result.metrics.enabled); self.assertFalse(result.bulk_read)
        self.assertEqual(result.marker,'existing-constructor-body')

    def test_both_readers_preserve_arguments_columns_and_values(self):
        values = [(None,2**63-1,-(2**63),1.25,'Tiếng Việt 🍀',b'\x00\xff')]
        for bulk in (False,True):
            calls = []
            class Raw:
                def __iter__(self): calls.append('iterate'); return iter(values)
            class Cursor:
                columnNames = ['values']
                def raw(self): calls.append('raw'); return Raw()
            class SQL:
                def exec(self,*args): calls.append(('exec',args)); return Cursor()
                def materialize(self,*args): calls.append(('complete',args)); return ['values'],values
            db = types.SimpleNamespace(bulk_read=bulk,storage=types.SimpleNamespace(sql=SQL()))
            self.assertEqual(namespace()['Connection'](db).read('original SQL',('bind',)),(['values'],values))
            self.assertEqual(calls,[('complete',('original SQL','bind'))]if bulk else[('exec',('original SQL','bind')),'raw','iterate'])

    def test_unavailable_reader_falls_back_before_one_sql_execution(self):
        calls = []
        class SQL:
            def materialize(self,*args): calls.append('resolve'); return None
            def exec(self,*args): calls.append('exec'); return types.SimpleNamespace(columnNames=['n'],raw=lambda:iter([[1]]))
        db = types.SimpleNamespace(bulk_read=True,storage=types.SimpleNamespace(sql=SQL()))
        self.assertEqual(namespace()['Connection'](db).read('x'),(['n'],[[1]]))
        self.assertEqual(calls,['resolve','exec'])

    def test_dispatched_reader_failure_never_retries_statement(self):
        original = ValueError('original consume failure'); calls = []
        class SQL:
            def materialize(self,*args): calls.append('complete'); raise original
            def exec(self,*args): raise AssertionError('Dispatched statement replayed')
        db = types.SimpleNamespace(bulk_read=True,storage=types.SimpleNamespace(sql=SQL()))
        try: namespace()['Connection'](db).read('x')
        except ValueError as caught: self.assertIs(caught,original)
        else: self.fail('Original failure swallowed')
        self.assertEqual(calls,['complete'])

    def test_wrong_baseline_or_ambiguous_hooks_do_not_create_output(self):
        with self.assertRaises(ValueError):backport.transform_adapter(ADAPTER+'from pathlib import Path\n')
        with self.assertRaises(ValueError):backport.transform_worker(WORKER.replace('    async def alarm(self):','    async def changed_alarm(self):'))
        root = Path(__file__).resolve().parents[1]; work = root/'work';work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='legacy-meter-guard-',dir=work)as folder:
            source,output = Path(folder)/'source',Path(folder)/'candidate';source.mkdir()
            (source/'backend_worker.py').write_text(WORKER,encoding='utf-8')
            with self.assertRaises(ValueError):backport.stage(source,output,root)
            self.assertFalse(output.exists())


if __name__=='__main__':unittest.main()
