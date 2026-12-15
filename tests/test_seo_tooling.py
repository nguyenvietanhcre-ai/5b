import contextlib,io,shutil,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from scripts import check_pages

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('node'), 'Node is required for static builder checks; the host CI job runs these tests.')
class SeoToolingTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.temp.cleanup)
  cls.built=Path(cls.temp.name)/'built'
  subprocess.run(['node',str(ROOT/'scripts/build-pages.cjs'),str(cls.built),'python'],check=True,capture_output=True)
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.output=Path(self.temp.name)/'pages';shutil.copytree(self.built,self.output)
 def check(self):
  with contextlib.redirect_stdout(io.StringIO()):check_pages.check(self.output,'python')
 def test_valid_native_routes_do_not_change_sitemap(self):
  home=self.output/'index.html';html=home.read_text(encoding='utf-8')
  home.write_text(html.replace('</body>','<a href="/seo-native-fixture/">Native page</a></body>'),encoding='utf-8')
  routes={**check_pages.WEBSITE_PAGES,'/seo-native-fixture/':'admissions.html'}
  with patch.object(check_pages,'WEBSITE_PAGES',routes):self.check()
  sitemap=(self.output/'sitemap.xml').read_text(encoding='utf-8')
  self.assertEqual(sitemap.count('<loc>'),8)
  self.assertNotIn('/seo-native-fixture/',sitemap)
 def test_broken_link_is_still_rejected(self):
  home=self.output/'index.html';html=home.read_text(encoding='utf-8')
  home.write_text(html.replace('</body>','<a href="missing-seo-route/">Broken link</a></body>'),encoding='utf-8')
  with self.assertRaises(AssertionError):self.check()
 def test_native_target_must_exist_in_explicit_server_allowlist(self):
  home=self.output/'index.html';html=home.read_text(encoding='utf-8')
  home.write_text(html.replace('</body>','<a href="/seo-native-fixture/">Missing native source</a></body>'),encoding='utf-8')
  routes={**check_pages.WEBSITE_PAGES,'/seo-native-fixture/':'no-such-native-file.html'}
  with patch.object(check_pages,'WEBSITE_PAGES',routes):
   with self.assertRaises(AssertionError):self.check()
 def test_404_keeps_shared_installed_app_identity_and_noindex(self):
  source=(ROOT/'frontend/index.html').read_text(encoding='utf-8');error=(self.output/'404.html').read_text(encoding='utf-8')
  for expected in ('application-name','apple-mobile-web-app-title','/manifest.webmanifest','/apple-touch-icon.png'):
   self.assertIn(expected,source);self.assertIn(expected,error)
  self.assertEqual(error.count('name="application-name"'),1)
  self.assertIn('<meta name="robots" content="noindex">',error)

if __name__=='__main__':unittest.main()
