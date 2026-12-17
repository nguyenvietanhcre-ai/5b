import unittest
from pathlib import Path
from backend.assets import legacy_redirect,public_assets
from backend.server import LEARNING_ROUTES,WEBSITE_PAGES


class RetiredRouteTests(unittest.TestCase):
    def test_retired_pages_are_redirects_without_an_application_mount(self):
        for route,destination in {'/linh-vat/':'/tai-khoan/','/luyen-hinh-do-luong/':'/thi-thu/','/cham-chua-ai/':'/tai-khoan/','/trai-nghiem/':'/gia-dinh/','/xem-hoat-canh.html':'/tai-khoan/','/ui-review/demo-1.html':'/goc-hoc-tap/'}.items():
            self.assertEqual(legacy_redirect(route),destination)
            self.assertNotIn(route,WEBSITE_PAGES)
        self.assertNotIn('linh-vat',LEARNING_ROUTES)
        self.assertIsNone(legacy_redirect('/tai-khoan/'))
        self.assertIsNone(legacy_redirect('/api/family/google/callback'))

    def test_allowlist_has_no_retired_assets_and_keeps_active_privileged_pages(self):
        assets=public_assets()
        for name in ('/xem-hoat-canh.js','/geometry-pilot.js','/ai-feedback.js','/trial-experience.js','/ui-review/common.js'):
            self.assertNotIn(name,assets)
        for name in ('/practice-ai.js','/learning-modules/profile.js','/school-exams.js','/weekly-reports.js','/learning-journey.js'):
            self.assertIn(name,assets)
        for route in ('/kiem-tra-ca-nhan/','/bao-cao-tuan/','/quan-tri/hanh-trinh/','/de-theo-truong/'):
            self.assertIn(route,WEBSITE_PAGES)
