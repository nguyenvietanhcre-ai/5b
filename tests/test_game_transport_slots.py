"""Native hourly Boss IDs retain the same owner/CSRF subscription guard."""
import os,unittest
import importlib
from types import SimpleNamespace
from unittest.mock import patch
from backend import game_live

class BossSlotCompatibility(unittest.TestCase):
    def setUp(self):
        # Public uses the portable freeze module; current Native retains its
        # server function. Prevent either test path reading a live state file.
        try:module=importlib.import_module('backend.deployment_state')
        except ModuleNotFoundError as error:
            if error.name!='backend.deployment_state':raise
        else:
            guard=patch.object(module,'website_cutover_frozen',return_value=False);guard.start();self.addCleanup(guard.stop)
    def request(self,identity,game='boss'):
        return SimpleNamespace(path='/api/v1/games/live?game='+game+'&room='+identity,headers={'Sec-WebSocket-Protocol':'5bmath-live'})
    def test_scheduled_and_existing_minute_slots_keep_owner_delegate(self):
        for name in ('sang','toi','test0010'):
            handler=self.request('2026-12-22-'+name)
            with patch('backend.server.website_cutover_frozen',return_value=False),patch.object(game_live,'_capability',return_value=42)as check,patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'0'}):
                self.assertEqual(game_live.subscription(handler),('boss','2026-12-22-'+name,42));check.assert_called_once_with(handler,'boss','2026-12-22-'+name,False)
    def test_hourly_slots_only_accept_when_native_test_mode_is_enabled(self):
        for hour in ('00','07','23'):
            handler=self.request('2026-12-22-test-h'+hour)
            with patch('backend.server.website_cutover_frozen',return_value=False),patch.object(game_live,'_capability',return_value=(42,5))as check,patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'1'}):
                self.assertEqual(game_live.subscription(handler,True),('boss','2026-12-22-test-h'+hour,(42,5)));check.assert_called_once_with(handler,'boss','2026-12-22-test-h'+hour,True)
    def test_hourly_mode_off_rejects_before_owner_lookup(self):
        handler=self.request('2026-12-22-test-h07')
        with patch('backend.server.website_cutover_frozen',return_value=False),patch.object(game_live,'_capability')as check,patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'0'}):
            with self.assertRaises(game_live.api.APIError):game_live.subscription(handler)
            check.assert_not_called()
    def test_hourly_format_and_range_remain_bounded(self):
        with patch('backend.server.website_cutover_frozen',return_value=False),patch.object(game_live,'_capability')as check,patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'1'}):
            for suffix in ('h24','h99','h0','h007','H07','h07extra'):
                with self.subTest(suffix=suffix),self.assertRaises(game_live.api.APIError):game_live.subscription(self.request('2026-12-22-test-'+suffix))
            check.assert_not_called()
    def test_duel_ids_keep_exact_owner_check_in_both_modes(self):
        for flag in ('0','1'):
            handler=self.request('a'*32,'duel')
            with patch('backend.server.website_cutover_frozen',return_value=False),patch.object(game_live,'_capability',return_value=42)as check,patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':flag}):
                self.assertEqual(game_live.subscription(handler),('duel','a'*32,42));check.assert_called_once_with(handler,'duel','a'*32,False)

if __name__=='__main__':unittest.main()
