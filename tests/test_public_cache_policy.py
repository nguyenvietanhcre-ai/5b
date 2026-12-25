import unittest
from types import SimpleNamespace
from backend.public_cache import Control, invalidates, invalidates_request, response_headers


class PublicCachePolicyTests(unittest.TestCase):
    def test_public_allowlist_and_credentials(self):
        self.assertIn('s-maxage=3600',response_headers({},'/api/website/legal',200)['Cache-Control'])
        for key in ('Cookie','Authorization','X-Family-Context','X-CSRF-Token'):
            self.assertEqual(response_headers({key:'canary'},'/api/website/legal',200),{})
        for path in ('/api/v1/page-bootstrap','/api/v1/session','/api/family/state','/api/v1/member-entitlements','/api/v1/school-exams'):
            self.assertEqual(response_headers({},path,200),{})
        for status in (400,401,403,404,429,500,503):
            self.assertEqual(response_headers({},'/api/website/legal',status),{})

    def test_successful_admin_only_invalidation(self):
        owner=SimpleNamespace(_public_cache_control=Control())
        handler=SimpleNamespace(server=owner,command='POST',path='/api/staff/public-cache/invalidate',_public_cache_last_status=403)
        before=owner._public_cache_control.version
        @invalidates_request
        def execute(request):return request._public_cache_last_status
        self.assertEqual(execute(handler),403)
        self.assertEqual(owner._public_cache_control.version,before)
        handler._public_cache_last_status=200
        execute(handler)
        self.assertNotEqual(owner._public_cache_control.version,before)
        version=owner._public_cache_control.version
        handler.path='/api/v1/exams/4/scratch'
        execute(handler)
        self.assertEqual(owner._public_cache_control.version,version)

    def test_admin_writes_and_cold_owner_versions(self):
        self.assertNotEqual(Control().version,Control().version)
        for path in ('/api/staff/lessons','/api/staff/site-visibility','/api/website/admin/business','/__ops/content-release'):
            self.assertTrue(invalidates('POST',path))
            self.assertFalse(invalidates('GET',path))
        self.assertFalse(invalidates('POST','/api/v1/heartbeat'))


if __name__=='__main__':unittest.main()
