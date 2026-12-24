"""Full authenticated admission, race and rollback with the batch flag on."""
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import arena_candidate_reads as batch, game_claims as claims, platform_api as api
from backend.arena import Arena
from backend.database import initialize
import test_arena_penalties as arena_fixtures


class ArenaBatchAdmissionTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[1]/'work'/'arena-batch-admission-qa';root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'full-api.sqlite3';initialize(self.path);api.seed_catalog(self.path)
        self.server=SimpleNamespace(database_path=self.path,review_upgrades=True,arena=Arena())
        self.clock=time.time()
        for p in(patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}),patch.object(api,'ITERATIONS',1000),patch('backend.arena.time.time',side_effect=lambda:self.clock)):
            p.start();self.addCleanup(p.stop)
        self.clients=[arena_fixtures.ArenaPenaltyTests.user(self)for _ in range(5)]

    def lobby(self,public=True):
        first=self.clients[0].call('arena',{'action':'create','scope':'weekly','public':public,'requestKey':'qa-host-first'})
        second=self.clients[1].call('arena',{'action':'create','scope':'weekly','public':False,'requestKey':'qa-host-second'})
        self.assertEqual(len(self.server.arena.rooms),2)
        return first,second

    def counts(self):
        with api.connect(self.path)as db:
            return {name:db.execute('SELECT count(*) FROM '+name).fetchone()[0]for name in('daily_usage','game_claims','game_claim_requests','arena_members')}

    def test_quick_uses_actual_batch_and_replay_never_charges_twice(self):
        first,_=self.lobby()
        self.clock+=1
        self.clients[3].call('arena',{'action':'create','scope':'weekly','public':True,'requestKey':'qa-eligible-second-public'})
        original=batch.candidate_view;seen=[]
        def observed(db,candidates):
            view=original(db,candidates);seen.append(isinstance(view,batch.CandidateReads));return view
        body={'action':'quick','scope':'weekly','requestKey':'qa-quick-once'}
        with patch.object(batch,'candidate_view',observed):result=self.clients[2].call('arena',body)
        self.assertTrue(any(seen));self.assertEqual(result['code'],first['code'])
        state=self.counts();self.assertEqual(state['daily_usage'],2)
        replay=self.clients[2].call('arena',body)
        self.assertEqual(replay['code'],result['code']);self.assertEqual(self.counts(),state)

    def test_two_joiners_race_for_one_public_seat(self):
        first,_=self.lobby()
        def join(index):
            try:return self.clients[index].call('arena',{'action':'join','code':first['code'],'requestKey':'qa-race-'+str(index)})
            except api.APIError as error:return error.status
        with ThreadPoolExecutor(max_workers=2)as pool:values=list(pool.map(join,(2,3)))
        self.assertEqual(sum(isinstance(v,dict)for v in values),1)
        self.assertEqual(len(self.server.arena.rooms[first['code']]['players']),2)
        self.assertEqual(self.counts()['daily_usage'],2)
        self.assertEqual(self.counts()['game_claim_requests'],3)

    def test_failure_after_charge_and_claim_restores_db_and_room_then_retry(self):
        first,_=self.lobby();before=self.counts();snapshot=self.server.arena.checkpoint()
        body={'action':'join','code':first['code'],'requestKey':'qa-fault-retry'}
        with patch.object(claims,'remember',side_effect=RuntimeError('synthetic-after-charge-before-commit')):
            with self.assertRaises(RuntimeError):self.clients[2].call('arena',body)
        self.assertEqual(self.counts(),before);self.assertEqual(self.server.arena.rooms,snapshot['rooms'])
        result=self.clients[2].call('arena',body);self.assertEqual(result['code'],first['code'])
        self.assertEqual(self.counts()['daily_usage'],2)

    def test_private_join_challenge_accept_and_final_quota_recheck(self):
        first,_=self.lobby(public=False)
        joined=self.clients[2].call('arena',{'action':'join','code':first['code'],'requestKey':'qa-private-join'})
        self.assertEqual(self.counts()['daily_usage'],0)
        self.clients[0].call('arena',{'action':'accept',**first})
        self.assertEqual(self.counts()['daily_usage'],2)
        self.assertEqual(joined['code'],first['code'])
        # A different account cannot use the owner's room credentials.
        with self.assertRaises(api.APIError):self.clients[4].call('arena',{'action':'state',**first})

    def test_flag_rollback_keeps_live_claim_nonce_and_new_usage(self):
        first,_=self.lobby()
        body={'action':'quick','scope':'weekly','requestKey':'qa-switch-off'}
        result=self.clients[2].call('arena',body);before=self.counts()
        with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'0'}):
            replay=self.clients[2].call('arena',body)
            self.assertEqual(replay['code'],first['code']);self.assertEqual(replay['gameClaim']['claimId'],result['gameClaim']['claimId'])
            self.assertEqual(self.counts(),before)
            self.assertIn('status',self.clients[0].call('arena',{'action':'state',**first}))


if __name__=='__main__':unittest.main()
