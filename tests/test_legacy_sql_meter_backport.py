"""Safety and business-boundary contracts for the frozen legacy patcher."""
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
'''


class LegacyBackportTests(unittest.TestCase):
    def test_existing_do_business_bodies_and_edge_router_are_unchanged(self):
        old, new = ast.parse(WORKER), ast.parse(backport.transform_worker(WORKER))
        classes = lambda tree: {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
        a, b = classes(old), classes(new)
        self.assertEqual(ast.dump(a['Default']), ast.dump(b['Default']))
        methods = lambda cls: {node.name: node for node in cls.body if isinstance(node, ast.AsyncFunctionDef)}
        before, after = methods(a['SchoolBackend']), methods(b['SchoolBackend'])
        for name in ('fetch', 'alarm'):
            expected = ast.dump(ast.Module(body=before[name].body, type_ignores=[]))
            actual = ast.dump(ast.Module(body=after['_unmetered_' + name].body, type_ignores=[]))
            self.assertEqual(actual, expected)

    def test_adapter_construction_is_transparent_and_does_no_sql(self):
        class Storage:
            @property
            def sql(self):
                raise AssertionError('Constructor executed SQL')
        storage, arena = Storage(), object()
        module = types.ModuleType('sql_meter')
        module.CloudCollector = lambda: types.SimpleNamespace(enabled=False)
        module.wrap = lambda original, collector: original
        namespace = {}
        with patch.dict(sys.modules, {'sql_meter': module}):
            exec(compile(backport.transform_adapter(ADAPTER), '<synthetic-adapter>', 'exec'), namespace)
        result = namespace['StorageDatabase'](storage, arena)
        self.assertIs(result.storage, storage)
        self.assertIs(result.arena, arena)
        self.assertFalse(result.metrics.enabled)
        self.assertEqual(result.marker, 'existing-constructor-body')

    def test_wrong_baseline_or_ambiguous_hooks_leave_output_absent(self):
        with self.assertRaises(ValueError):
            backport.transform_adapter(ADAPTER + 'from pathlib import Path\n')
        with self.assertRaises(ValueError):
            backport.transform_worker(WORKER.replace('    async def alarm(self):', '    async def changed_alarm(self):'))
        root = Path(__file__).resolve().parents[1]
        work = root / 'work'
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='legacy-meter-guard-', dir=work) as folder:
            source, output = Path(folder) / 'source', Path(folder) / 'candidate'
            source.mkdir()
            (source / 'backend_worker.py').write_text(WORKER, encoding='utf-8')
            with self.assertRaises(ValueError):
                backport.stage(source, output, root)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
