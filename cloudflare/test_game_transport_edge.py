"""Compile the actual edge entrypoint and reject every attempt to access a DO."""
import ast,asyncio,unittest
from pathlib import Path
from urllib.parse import urlsplit
from types import SimpleNamespace

class NoStore:
    GAME_PUSH_V1='0'
    def __getattr__(self,name):raise AssertionError('Capability woke a Durable Object: '+name)
class Response:
    @staticmethod
    def json(payload,status=200,headers=None):return SimpleNamespace(payload=payload,status=status,headers=headers)

class EdgeCapabilities(unittest.TestCase):
    def entrypoint(self):
        tree=ast.parse(Path(__file__).with_name('backend_worker.py').read_text(encoding='utf-8'))
        selected=ast.Module(body=[n for n in tree.body if isinstance(n,ast.ClassDef)and n.name=='Default'],type_ignores=[])
        space={'WorkerEntrypoint':object,'Response':Response,'urlsplit':urlsplit};exec(compile(selected,'actual-edge-entrypoint','exec'),space)
        entry=space['Default']();entry.env=NoStore();return entry
    def test_cloud_capability_is_explicit_fallback_without_storage_or_identity(self):
        result=asyncio.run(self.entrypoint().fetch(SimpleNamespace(url='https://qa.example.test/api/v1/games/capabilities',method='GET')))
        self.assertEqual(result.status,200);self.assertFalse(result.payload['websocket'])
        self.assertEqual(result.payload['fallback'],'poll');self.assertEqual(result.payload['games'],[])
        self.assertIsNone(result.payload['path']);self.assertEqual(result.headers,{'Cache-Control':'no-store'})
    def test_post_does_not_fall_through_to_the_tenant(self):
        result=asyncio.run(self.entrypoint().fetch(SimpleNamespace(url='https://qa.example.test/api/v1/games/capabilities',method='POST')))
        self.assertEqual(result.status,405)
    def test_opt_in_advertises_websocket_without_opening_a_store(self):
        entry=self.entrypoint();entry.env.GAME_PUSH_V1='1'
        result=asyncio.run(entry.fetch(SimpleNamespace(url='https://qa.example.test/api/v1/games/capabilities',method='GET')))
        self.assertEqual(result.status,200);self.assertTrue(result.payload['websocket'])
        self.assertEqual(result.payload['path'],'/api/v1/games/live')
        self.assertEqual(result.payload['games'],['duel','capture_flag','animal_race','boss'])
        self.assertEqual(result.payload['fallback'],'poll')
        self.assertEqual(result.headers,{'Cache-Control':'no-store'})

if __name__=='__main__':unittest.main()
