"""Native capability routing requires no learner identity or gameplay DB."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend.server import Handler

class CapabilityHandler(Handler):
    def __init__(self,method='GET'):
        self.path='/api/v1/games/capabilities';self.command=method
        self.server=SimpleNamespace();self.api_headers={};self.replies=[]
    def visibility_gate(self):return False
    def json_response(self,status,payload):self.replies.append((status,payload))
    def platform_request(self,*args):raise AssertionError('Capability opened authenticated business handler')

class NativeCapabilities(unittest.TestCase):
    def test_get_public_capability_without_identity_or_database(self):
        handler=CapabilityHandler()
        with patch('backend.server.website_cutover_frozen',return_value=False):handler.do_GET()
        status,payload=handler.replies.pop();self.assertEqual(status,200)
        self.assertTrue(payload['websocket']);self.assertEqual(payload['path'],'/api/v1/games/live')
        self.assertEqual(set(payload['games']),{'duel','boss','capture_flag','animal_race'})
        self.assertFalse(set(payload)&{'account','studentId','room','token','csrf'})
    def test_post_is_method_error_without_business_dispatch(self):
        handler=CapabilityHandler('POST')
        with patch('backend.server.website_cutover_frozen',return_value=False):handler.do_POST()
        self.assertEqual(handler.replies[0][0],405)
    def test_cutover_guard_still_applies(self):
        handler=CapabilityHandler()
        with patch('backend.server.website_cutover_frozen',return_value=True):handler.do_GET()
        self.assertEqual(handler.replies[0][0],503)

if __name__=='__main__':unittest.main()
