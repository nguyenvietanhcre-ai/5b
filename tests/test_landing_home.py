"""Landing SSR and private-cookie cache separation; no real identities."""
import threading,unittest
from urllib.request import Request,urlopen
from unittest.mock import patch
from backend.server import Handler,ThreadingHTTPServer,home_session_hint,website_html

class LandingHomeTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
  cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
  cls.base='http://127.0.0.1:'+str(cls.server.server_port)
 @classmethod
 def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.thread.join(timeout=5)
 def test_guest_document_is_complete_without_bootstrap_or_javascript(self):
  with patch('backend.platform_api.connect',side_effect=AssertionError('Guest landing must not open application database')):
   with urlopen(self.base+'/',timeout=5)as response:
    html=response.read().decode();self.assertEqual(response.status,200)
  self.assertEqual(html.count('data-section='),8);self.assertEqual(html.count('<h1 '),1)
  self.assertIn('data-home-session="none"',html);self.assertIn('đúng năng lực',html)
  for unwanted in ('app.js','practice-ai.js','learning-journey.js','app-shell.js','platform-api.js','page-loader','preview-auth'):
   self.assertNotIn('src="/'+unwanted,html)
  self.assertNotIn('id="preview-auth"',html);self.assertIn('landing-home.js',html)
 def test_cookie_marker_is_hint_only_and_response_is_not_shared(self):
  for cookie,hint in [('5bmath_family=expired','family'),('5bmath_session=expired','legacy'),('5bmath_staff=expired','staff')]:
   with self.subTest(hint=hint),urlopen(Request(self.base+'/',headers={'Cookie':cookie}),timeout=5)as response:
    html=response.read().decode();self.assertIn('data-home-session="'+hint+'"',html)
    self.assertEqual(response.headers['Cache-Control'],'no-store')
    self.assertIn('Học miễn phí ngay',html);self.assertNotIn('expired',html)
 def test_cookie_presence_matches_exact_names_and_family_has_priority(self):
  self.assertEqual(home_session_hint('not_5bmath_family=x; tracking=ok'),'none')
  self.assertEqual(home_session_hint('5bmath_staff=x; 5bmath_family=y'),'family')
 def test_private_shared_shell_keeps_its_dependencies(self):
  html=website_html(b'<html><head></head><body>private</body></html>')
  self.assertIn(b'app-shell.js',html);self.assertIn(b'family-profiles.js',html)
 def test_legacy_login_remains_available(self):
  with urlopen(self.base+'/legacy-login.html?legacy_login=1',timeout=5)as response:html=response.read().decode()
  self.assertIn('app.js',html);self.assertIn('data-backend="database"',html)
  self.assertIn('name="robots" content="noindex"',html)

if __name__=='__main__':unittest.main()
