import hashlib,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from backend.database import initialize
from backend.server import Handler,ThreadingHTTPServer,FRONTEND

class LocalFontTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.path=Path(cls.temp.name)/'test.sqlite3';initialize(cls.path)
  cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);cls.server.database_path=cls.path
  cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start();cls.base='http://127.0.0.1:'+str(cls.server.server_port);cls.http=build_opener(ProxyHandler({}))
 @classmethod
 def tearDownClass(cls):cls.server.shutdown();cls.thread.join();cls.server.server_close();cls.temp.cleanup()
 def test_fonts_are_real_woff2_immutable_and_same_origin(self):
  fonts=list((FRONTEND/'fonts').glob('*.woff2'));self.assertEqual(len(fonts),15)
  for font in fonts:
   with self.http.open(self.base+'/fonts/'+font.name) as r:
    data=r.read();self.assertEqual(r.status,200);self.assertEqual(r.headers['Content-Type'],'font/woff2');self.assertIn('immutable',r.headers['Cache-Control']);self.assertEqual(data[:4],b'wOF2');self.assertIn(hashlib.sha256(data).hexdigest()[:16],font.name)
 def test_shared_styles_have_no_remote_font_dependency_and_include_license(self):
  with self.http.open(self.base+'/styles.css') as r:css=r.read().decode()
  self.assertNotIn('fonts.googleapis.com',css);self.assertNotIn('fonts.gstatic.com',css)
  with self.http.open(self.base+'/fonts/BeVietnamPro-OFL.txt') as r:self.assertIn('SIL OPEN FONT LICENSE',r.read().decode())
 def test_unlisted_font_is_not_exposed(self):
  with self.assertRaises(HTTPError) as result:self.http.open(self.base+'/fonts/not-listed.woff2')
  self.assertEqual(result.exception.code,404)
