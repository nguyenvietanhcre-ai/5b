import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
import test_room_settlement as fixtures
from test_room_runtime import duel, store, NOW
from backend.arena import Arena
from backend import game_claims as claims
from backend.room_admission import reserve_new, reservation, activate, pending
from backend.room_protocol import RoomError


class AdmissionTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RoomSettlementTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.RoomSettlementTests.tearDownClass.__func__)
    setUp = fixtures.RoomSettlementTests.setUp

    def prepared(self):
        student = self.students[0]
        state = duel()
        token = next(iter(state['room']['players']))
        state['room']['players'] = {token: state['room']['players'][token]}
        state['room']['players'][token]['accountId'] = student['account_id']
        state['room']['status'] = 'waiting'
        state['members'] = {str(student['id']): {'token': token, 'accountId': student['account_id']}}
        session = {'student_id': student['id'], 'account_id': student['account_id']}
        handler = SimpleNamespace(server=SimpleNamespace(arena=Arena(), database_path=self.path, game_claim_clock=lambda:NOW),
                                  headers={'Host': 'localhost:8765'}, path='/api/v1/arena')
        return handler, session, state

    def reserve(self, body=None):
        handler, session, state = self.prepared()
        return reserve_new(handler, self.db, session, 'synthetic', body or {'requestKey': 'synthetic-request1'}, state, NOW)

    def test_reservation_keeps_only_route_metadata_in_public_claim(self):
        result = self.reserve()
        row = claims._row(self.db, result['actor']['studentId'])
        self.assertTrue(claims.room_owned(row))
        self.assertNotIn('questions', row['payload_json'])
        self.assertNotIn('answer', row['payload_json'])
        self.assertEqual(result['state'], 'reserved')
        self.assertEqual(len(pending(self.db, NOW)), 1)

    def test_lost_initialize_ack_reuses_same_room_generation_and_snapshot(self):
        result = self.reserve()
        room = store()
        self.addCleanup(room.db.close)
        envelope = result['envelope']
        ack = room.initialize(envelope['tenant'], envelope['game'], envelope['roomId'], envelope['snapshot'], envelope['admissions'])
        replay = self.reserve()
        self.assertEqual(result, replay)
        self.assertTrue(room.initialize(envelope['tenant'], envelope['game'], envelope['roomId'], envelope['snapshot'], envelope['admissions'])['replayed'])
        activate(self.db, result['roomKey'], result['actor'], result['controlId'], ack)
        self.assertEqual(reservation(self.db, result['roomKey'], result['actor']['studentId'])['state'], 'active')
        self.assertEqual(pending(self.db, NOW), [])
        self.assertEqual(self.db.execute('SELECT payload_json FROM game_room_control_outbox_v1').fetchone()[0], '{}')

    def test_different_game_or_nonce_cannot_open_second_room(self):
        self.reserve()
        with self.assertRaises(ValueError) as error:
            self.reserve({'requestKey': 'synthetic-request2'})
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.db.execute('SELECT count(*) FROM game_room_routes_v1').fetchone()[0], 1)

    def test_same_nonce_with_changed_options_is_rejected(self):
        self.reserve()
        with self.assertRaises(RoomError):
            self.reserve({'requestKey': 'synthetic-request1', 'public': True})

    def test_lease_expiry_does_not_free_unconfirmed_room_owner(self):
        result = self.reserve()
        handler, session, _ = self.prepared()
        handler.server.game_claim_clock = lambda: NOW + 10 ** 10
        current = claims.current(handler, self.db, session)
        self.assertEqual(current['claim_id'], result['actor']['generation'])
        self.assertFalse(claims.occupants_available(handler, self.db, 'capture_flag', 'b' * 32, [session['student_id']]))

    def test_changed_generation_cannot_activate_old_reservation(self):
        result = self.reserve()
        self.db.execute('UPDATE game_claims SET claim_id=?', ('f' * 32,))
        with self.assertRaises(RoomError):
            activate(self.db, result['roomKey'], result['actor'], result['controlId'], {'identity': result['roomKey'], 'initialized': True})
        self.assertEqual(len(pending(self.db, NOW)), 1)

    def test_summary_retains_room_route_without_loading_legacy_ram(self):
        result = self.reserve()
        handler, session, _ = self.prepared()
        reconcile, value = claims.peek_summary(handler, self.db, session)
        self.assertFalse(reconcile)
        self.assertEqual(value['roomRuntime'], 'room-v1')
        self.assertEqual(value['roomId'], result['envelope']['roomId'])

    def test_legacy_global_reconciliation_cannot_free_reserved_room_claim(self):
        reserved=self.reserve()
        claims.sync_duel(self.db,Arena())
        self.assertEqual(claims._row(self.db,reserved['actor']['studentId'])['claim_id'],reserved['actor']['generation'])


if __name__ == '__main__':
    unittest.main()
