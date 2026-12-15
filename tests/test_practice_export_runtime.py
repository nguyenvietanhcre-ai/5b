"""Export transport capability is configured by trusted runtime setup only."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import os,unittest
from backend import server,practice_export_api as exports,platform_api as api,capacity_worker
from backend.asgi_server import RequestHandler

class PracticeExportRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'MAM_TOAN_CLEAN_LIBRARY':'1','MAM_TOAN_PRACTICE_EXPORT':'1','MAM_TOAN_PRACTICE_EXPORT_PORTS':'19366'})
        self.env.start();self.addCleanup(self.env.stop)
        self.attach=patch('backend.sgk_free_bank.attach_server');self.attach.start();self.addCleanup(self.attach.stop)
        self.origin=patch.object(api,'public_origin',return_value='http://127.0.0.1:19366');self.origin.start();self.addCleanup(self.origin.stop)
        self.runtime=SimpleNamespace(server_port=8000,server_address=('0.0.0.0',8000))
        server.configure_runtime(self.runtime,SimpleNamespace(database=Path('work/export-gate-fixture.sqlite3'),port=8000))
        self.addCleanup(self.runtime.game_reads.close);self.addCleanup(self.runtime.game_writes.close)
    def handler(self,runtime=None,host='127.0.0.1:19366'):
        headers=[(b'host',host.encode()),(b'origin',b'http://127.0.0.1:19366'),(b'x-csrf-token',b'trusted-session-csrf')]
        return RequestHandler(runtime or self.runtime,{'type':'http','method':'POST','path':'/api/v1/practice-export','headers':headers})
    def test_configured_asgi_runtime_allows_only_loopback_hosts(self):
        self.assertNotIsInstance(self.runtime,exports.HTTPServer)
        for host in ('127.0.0.1:19366','localhost:19366','[::1]:19366'):
            with self.subTest(host=host):self.assertTrue(exports.available(self.handler(host=host)))
    def test_capacity_worker_setup_receives_same_native_capability(self):
        previous=capacity_worker._runtime
        try:
            capacity_worker.initialize('work/export-worker-gate-fixture.sqlite3',8000)
            runtime=capacity_worker._runtime
            self.assertTrue(exports.available(self.handler(runtime)))
            runtime.capacity_reads.close();runtime.game_reads.close();runtime.game_writes.close()
        finally:capacity_worker._runtime=previous
    def test_fake_runtime_and_request_marker_cannot_enable_export(self):
        fake=SimpleNamespace(native_python_backend=True,practice_export_enabled=True,practice_export_ports=frozenset({19366}))
        for marker in (None,True,'native',object()):
            fake._practice_export_native_runtime=marker;handler=self.handler(fake)
            handler.headers['X-Practice-Export-Native-Runtime']='true'
            self.assertFalse(exports.available(handler))
    def test_wrong_host_port_and_malformed_host_remain_denied(self):
        for host in ('5bmath.vn:19366','127.0.0.1:8765','127.0.0.1:19367','user@localhost:19366','127.0.0.1:19366/x','localhost:notaport'):
            with self.subTest(host=host):self.assertFalse(exports.available(self.handler(host=host)))
    def test_feature_native_flag_and_public_origin_remain_required(self):
        handler=self.handler()
        self.runtime.practice_export_enabled=False;self.assertFalse(exports.available(handler));self.runtime.practice_export_enabled=True
        self.runtime.native_python_backend=False;self.assertFalse(exports.available(handler));self.runtime.native_python_backend=True
        with patch.object(api,'public_origin',return_value='https://5bmath.vn'):self.assertFalse(exports.available(handler))
    def test_trusted_transport_still_requires_auth_origin_and_csrf(self):
        @contextmanager
        def connection(*args,**kwargs):yield object()
        handler=self.handler();body={'provider':'main'}
        with patch.object(api,'connect',connection),patch('backend.practice_export.export_pdf',return_value={'_binary':b'%PDF-qa'})as pdf:
            with patch.object(api,'read_session',return_value=None):
                with self.assertRaises(api.APIError)as error:exports.dispatch(handler,'POST','/api/v1/practice-export',body)
                self.assertEqual(error.exception.status,401)
            with patch.object(api,'read_session',return_value={'csrf_token':'trusted-session-csrf'}):
                handler.headers.replace_header('X-CSRF-Token','wrong')
                with self.assertRaises(api.APIError)as error:exports.dispatch(handler,'POST','/api/v1/practice-export',body)
                self.assertEqual(error.exception.status,403)
                handler.headers.replace_header('X-CSRF-Token','trusted-session-csrf');handler.headers.replace_header('Origin','https://elsewhere.example')
                with self.assertRaises(api.APIError)as error:exports.dispatch(handler,'POST','/api/v1/practice-export',body)
                self.assertEqual(error.exception.status,403);pdf.assert_not_called()
                handler.headers.replace_header('Origin','http://127.0.0.1:19366')
                result,status=exports.dispatch(handler,'POST','/api/v1/practice-export',body)
                self.assertEqual(status,200);self.assertEqual(result,{'_binary':b'%PDF-qa'});pdf.assert_called_once()

if __name__=='__main__':unittest.main()
