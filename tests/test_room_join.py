import json
import unittest
import test_room_admission as fixtures
from backend import game_claims as claims, game_limits
from backend.room_admission import reserve_new, reserve_join, activate, reject_join_after_proof
from backend.room_blueprints import participant
from backend.room_engine import RoomEngine
from backend.room_protocol import RoomError, fingerprint
from backend.room_settlement import settle
from backend.platform_api import read_session
from test_room_runtime import store, NOW


class JoinTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.AdmissionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.AdmissionTests.tearDownClass.__func__)

    def setUp(self):
        fixtures.AdmissionTests.setUp(self)
        self.prepared = fixtures.AdmissionTests.prepared.__get__(self)
        _, session, snapshot = self.prepared()
        self.host = self.clients[0]
        self.friend = self.clients[1]
        self.snapshot = snapshot
        self.room = store()
        self.addCleanup(self.room.db.close)
        self.engine = RoomEngine()

    def initialize(self, public=False):
        self.snapshot['room']['public'] = public
        r = reserve_new(self.host, self.db, read_session(self.host, self.db), 'synthetic',
                        {'requestKey': 'synthetic-create1', 'public': public}, self.snapshot, NOW)
        envelope = r['envelope']
        ack = self.room.initialize(envelope['tenant'], envelope['game'], envelope['roomId'], envelope['snapshot'], envelope['admissions'])
        activate(self.db, r['roomKey'], r['actor'], r['controlId'], ack)
        self.initial = r
        return r

    def reserve(self, request='synthetic-join1'):
        _, snapshot = self.room._load(self.initial['roomKey'])
        session = read_session(self.friend, self.db)
        return reserve_join(self.friend, self.db, session, 'synthetic',
                            {'requestKey': request, 'code': snapshot['room']['code']},
                            snapshot['room'], participant(self.friend, self.db, session), NOW + 1000)

    def test_join_lost_ack_replays_without_duplicate_main_member(self):
        self.initialize()
        joined = self.reserve()
        e = joined['envelope']
        ack = self.room.admit(joined['roomKey'], e['actor'], e['participant'], self.engine.admit, NOW + 1000)
        self.assertEqual(self.reserve(), joined)
        self.assertEqual(self.room.admit(joined['roomKey'], e['actor'], e['participant'], self.engine.admit, NOW + 2000), ack)
        activate(self.db, joined['roomKey'], joined['actor'], joined['controlId'], ack)
        activate(self.db, joined['roomKey'], joined['actor'], joined['controlId'], ack)
        self.assertEqual(self.db.execute('SELECT count(*) FROM arena_members').fetchone()[0], 2)
        self.assertEqual(ack['room']['status'], 'challenged')

    def test_public_pair_charged_once_and_room_auto_starts(self):
        self.initialize(public=True)
        joined = self.reserve()
        e = joined['envelope']
        ack = self.room.admit(joined['roomKey'], e['actor'], e['participant'], self.engine.admit, NOW + 1000)
        self.assertEqual(ack['room']['status'], 'preparing')
        self.reserve()
        self.assertEqual(self.db.execute("SELECT count(*) FROM daily_usage WHERE category='human'").fetchone()[0], 2)

    def test_timeout_is_not_proof_for_refund_or_releasing_claim(self):
        self.initialize(public=True)
        joined = self.reserve()
        with self.assertRaises(RoomError):
            reject_join_after_proof(self.db, joined['controlId'], {'committed': False, 'requestHash': fingerprint(joined['envelope']), 'status': 503})
        self.assertIsNotNone(claims._row(self.db, joined['actor']['studentId']))
        self.assertEqual(self.db.execute("SELECT count(*) FROM daily_usage WHERE category='human'").fetchone()[0], 2)

    def test_definitive_rejection_refunds_only_fresh_pair_charges(self):
        self.initialize(public=True)
        joined = self.reserve()
        proof = {'committed': False, 'requestHash': fingerprint(joined['envelope']), 'status': 409}
        self.assertTrue(reject_join_after_proof(self.db, joined['controlId'], proof)['closed'])
        self.assertIsNone(claims._row(self.db, joined['actor']['studentId']))
        self.assertEqual(self.db.execute("SELECT count(*) FROM daily_usage WHERE category='human'").fetchone()[0], 0)
        limits = game_limits.view(self.db, joined['actor']['studentId'], NOW)
        self.assertEqual(next(g for g in limits['games'] if g['id'] == 'duel')['used'], 0)
        self.reserve('synthetic-freshjoin')

    def test_host_closes_while_join_unconfirmed_settlement_reconciles_both(self):
        self.initialize(public=True)
        joined = self.reserve()
        self.room.command(self.initial['roomKey'], self.initial['actor'], 'synthetic-command1', 0,
                          {'action': 'leave'}, self.engine.command, NOW + 2000)
        event = self.room.pending(self.initial['roomKey'])[0]
        settle(self.db, event, NOW + 2000)
        self.assertEqual(self.db.execute('SELECT count(*) FROM game_claims').fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM daily_usage WHERE category='human'").fetchone()[0], 0)
        limits = game_limits.view(self.db, joined['actor']['studentId'], NOW)
        self.assertEqual(next(g for g in limits['games'] if g['id'] == 'duel')['used'], 0)


if __name__ == '__main__':
    unittest.main()
