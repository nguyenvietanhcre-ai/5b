import unittest,os
from datetime import datetime
from unittest.mock import patch
from backend import boss_core as core,platform_api as api
import test_boss_shared_decks as fixtures

class HourlyBossSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.SharedDeckApiTests('test_get_state_never_builds_bank_or_writes');self.addCleanup(self.f.doCleanups);self.f.setUp()
        mode=patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'1'});mode.start();self.addCleanup(mode.stop)
        self.f.now=int(datetime(2026,12,21,20,tzinfo=core.VN).timestamp());self.client=self.f.clients[0]
    def join(self):
        joined=self.f.join(self.client,1)
        self.body={'eventId':joined['event']['id'],'claimId':joined['gameClaim']['claimId'],'requestKey':'hourly-answer-0001','questionId':joined['event']['question']['id'],'answer':'2'}
        self.assertEqual(self.body['eventId'],'2026-12-21-test-h20');return joined
    def test_correct_answer_replay_and_next_question_preserve_single_damage(self):
        self.join();first=self.client.call('boss/answer',self.body)
        self.assertTrue(first['answer']['correct']);self.assertEqual(first['event']['hp'],99)
        self.assertEqual(first['event']['contribution'],1);self.assertIsNotNone(first['event']['question'])
        again=self.client.call('boss/answer',self.body);self.assertTrue(again['answer']['replayed']);self.assertEqual(again['event']['hp'],99)
        with api.connect(self.f.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM boss_answers').fetchone()[0],1)
    def test_wrong_answer_keeps_hp_then_correct_next_answer_works(self):
        self.join();first=self.client.call('boss/answer',{**self.body,'answer':'1'})
        self.assertFalse(first['answer']['correct']);self.assertEqual(first['event']['hp'],100)
        self.f.now+=3
        second=self.client.call('boss/answer',{**self.body,'questionId':first['event']['question']['id'],'requestKey':'hourly-answer-0002'})
        self.assertTrue(second['answer']['correct']);self.assertEqual(second['event']['hp'],99)
    def test_timeout_advance_moves_to_next_question_without_damage(self):
        joined=self.join();self.f.now+=61
        result=self.client.call('boss/advance',{'eventId':self.body['eventId'],'claimId':self.body['claimId']})
        self.assertEqual(result['event']['timedOut'],1);self.assertEqual(result['event']['resolved'],1)
        self.assertNotEqual(result['event']['question']['id'],joined['event']['question']['id']);self.assertEqual(result['event']['hp'],100)
    def test_other_profile_cannot_use_claim_or_submit_for_this_player(self):
        self.join();other=self.f.clients[1]
        for endpoint in ['boss/answer','boss/advance']:
            with self.subTest(endpoint=endpoint),self.assertRaises(api.APIError)as e:other.call(endpoint,self.body)
            self.assertEqual(e.exception.status,409)
        self.assertEqual(self.client.call('boss/state')['event']['hp'],100)
    def test_wrong_event_or_claim_still_rejected(self):
        self.join()
        for fields in [{'eventId':'2026-12-21-test-h21'},{'claimId':'foreign-claim'}]:
            with self.subTest(fields=fields),self.assertRaises(api.APIError)as e:self.client.call('boss/answer',{**self.body,**fields})
            self.assertEqual(e.exception.status,409)
    def test_each_hour_format_passes_to_claim_guard_on_both_actions(self):
        for suffix in [f'test-h{i:02d}'for i in range(24)]+['sang','toi','test1930']:
            for endpoint in ['boss/answer','boss/advance']:
                with self.subTest(suffix=suffix,endpoint=endpoint),self.assertRaises(api.APIError)as e:self.client.call(endpoint,{'eventId':'2026-12-21-'+suffix,'requestKey':'hourly-unclaimed-001'})
                self.assertEqual(e.exception.status,409)
    def test_invalid_hour_or_malformed_event_id_rejected(self):
        for suffix in ['test-h24','test-h99','test-h2','test-h-1','test-h20-extra','test-h20\n','']:
            for endpoint in ['boss/answer','boss/advance']:
                with self.subTest(suffix=suffix,endpoint=endpoint),self.assertRaises(api.APIError)as e:self.client.call(endpoint,{'eventId':'2026-12-21-'+suffix,'requestKey':'hourly-invalid-001'})
                self.assertEqual(e.exception.status,400)
    def test_answer_at_window_close_rejected_but_previous_answer_replay_kept(self):
        self.join();self.client.call('boss/answer',self.body);self.f.now+=1800
        again=self.client.call('boss/answer',self.body);self.assertTrue(again['answer']['replayed'])
        with self.assertRaises(api.APIError)as e:self.client.call('boss/answer',{**self.body,'requestKey':'hourly-after-end-001'})
        self.assertEqual(e.exception.status,409)

if __name__=='__main__':unittest.main(verbosity=2)
