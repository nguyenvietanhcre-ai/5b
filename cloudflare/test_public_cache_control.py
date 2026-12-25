"""Execute the actual DO fetch method with a store that forbids warm reads."""
import ast,asyncio,contextlib,unittest
from pathlib import Path
from types import SimpleNamespace,MethodType
from urllib.parse import urlsplit
from backend.public_cache import CONTROL_PATH,owner_control,invalidates


class Response:
    def __init__(self,status=200,payload=None):self.status,self.payload=status,payload
    @staticmethod
    def json(payload,**kwargs):return Response(kwargs.get('status',200),payload)


class NoStore:
    def __getattr__(self,name):raise AssertionError('Warm public gate touched storage: '+name)


class PublicCacheControlTests(unittest.TestCase):
    def owner(self):
        tree=ast.parse(Path(__file__).with_name('backend_worker.py').read_text(encoding='utf8'))
        cls=next(node for node in tree.body if isinstance(node,ast.ClassDef) and node.name=='SchoolBackend')
        method=next(node for node in cls.body if isinstance(node,ast.AsyncFunctionDef) and node.name=='fetch')
        namespace={'urlsplit':urlsplit,'CONTROL_PATH':CONTROL_PATH,'owner_control':owner_control,
                   'invalidates':invalidates,'Response':Response,
                   'Request':lambda url,method:SimpleNamespace(url=url,method=method),
                   'metric_scope':lambda *args:contextlib.nullcontext(),'metric_route':lambda path:path}
        exec(compile(ast.Module(body=[method],type_ignores=[]),'actual-do-fetch','exec'),namespace)
        owner=SimpleNamespace(database=SimpleNamespace(metrics=SimpleNamespace(prepare_reader=lambda:None)),
                              probes=0,hidden=False,write_status=200)
        async def dispatch(request):
            if urlsplit(request.url).path=='/api/site-visibility/check':
                owner.probes+=1
                return Response(503 if owner.hidden else 204)
            return Response(owner.write_status)
        owner._fetch=dispatch
        owner.fetch=MethodType(namespace['fetch'],owner)
        return owner

    def test_100_warm_control_probes_cannot_touch_storage(self):
        async def run():
            owner=self.owner();request=SimpleNamespace(url='https://qa.test'+CONTROL_PATH,method='GET')
            first=await owner.fetch(request)
            self.assertEqual(first.status,200);self.assertEqual(owner.probes,1)
            owner.database=NoStore()
            for _ in range(100):
                response=await owner.fetch(request)
                self.assertEqual(response.payload,first.payload)
            self.assertEqual(owner.probes,1)
        asyncio.run(run())

    def test_authorized_success_rotates_epoch_and_rechecks_maintenance(self):
        async def run():
            owner=self.owner();control=SimpleNamespace(url='https://qa.test'+CONTROL_PATH,method='GET')
            first=(await owner.fetch(control)).payload['version']
            owner.write_status=403
            await owner.fetch(SimpleNamespace(url='https://qa.test/api/staff/lessons',method='POST'))
            self.assertEqual((await owner.fetch(control)).payload['version'],first)
            owner.write_status=200;owner.hidden=True
            await owner.fetch(SimpleNamespace(url='https://qa.test/api/staff/site-visibility',method='POST'))
            self.assertNotEqual(owner_control(owner).version,first)
            self.assertEqual((await owner.fetch(control)).status,503)
            owner.hidden=False
            self.assertEqual((await owner.fetch(control)).status,200)
        asyncio.run(run())


if __name__=='__main__':unittest.main()
