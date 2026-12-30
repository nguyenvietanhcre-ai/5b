"""Synthetic rooms only. No connection to application/user databases."""
import json
import sqlite3
import unittest
from copy import deepcopy
from backend.arena import Arena
from backend.room_protocol import RoomError, identity, packed
from backend.room_store import RoomStore
from backend.room_engine import RoomEngine

NOW = 1800000000000
RID = 'a' * 32
ACTOR = {'studentId': 1, 'generation': '1' * 32}
OTHER = {'studentId': 2, 'generation': '2' * 32}


def duel():
    arena = Arena()
    questions = [{'id': 'synthetic-' + str(n), 'text': '1 + 1 = ?', 'answer': '2',
                  'difficulty': 0, 'responseMode': 'input'} for n in range(20)]
    first = arena.handle({'action': 'create', 'name': 'Mầm Một', 'grade': 5, 'accountId': 11},
                         question_provider=lambda *args: questions, now=NOW / 1000)
    room = arena.rooms[first['code']]
    room['id'] = RID
    second = arena.handle({'action': 'join', 'code': room['code'], 'name': 'Mầm Hai',
                           'grade': 5, 'accountId': 12}, now=NOW / 1000)
    arena.handle({'action': 'accept', 'code': room['code'], 'token': first['token']}, now=NOW / 1000)
    arena._tick(room, NOW / 1000 + 3)
    return {'game': 'duel', 'room': deepcopy(room), 'members': {
        '1': {'token': first['token'], 'accountId': 11}, '2': {'token': second['token'], 'accountId': 12}}}


def store():
    db = sqlite3.connect(':memory:')
    def tx(callback):
        with db:
            return callback()
    result = RoomStore(db, tx)
    result.install()
    return result


class RoomRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.store = store()
        self.addCleanup(self.store.db.close)
        self.state = duel()
        self.key = identity('qa', 'duel', RID)
        self.engine = RoomEngine()
        self.store.initialize('qa', 'duel', RID, self.state, [ACTOR, OTHER])

    def command(self, body, revision=0, key='synthetic-command1', actor=ACTOR, now=NOW + 4000):
        return self.store.command(self.key, actor, key, revision, body, self.engine.command, now)

    def test_room_schema_contains_no_accounts_or_ledger(self):
        names = {r[0] for r in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(names, {'room_questions_v1', 'room_state_v1', 'room_members_v1', 'room_commands_v1', 'room_outbox_v1', 'room_delivery_v1'})

    def test_large_generated_snapshot_keeps_mutable_state_small(self):
        target=store()
        self.addCleanup(target.db.close)
        state=duel()
        state['room']['questions']=[{**state['room']['questions'][0],'id':'synthetic-large-'+str(n),
                                    'text':'x'*10000} for n in range(80)]
        target.initialize('qa','duel',RID,state,[ACTOR,OTHER])
        self.assertGreater(len(target.db.execute('SELECT payload FROM room_questions_v1').fetchone()[0]),800000)
        self.assertLess(len(target.db.execute('SELECT payload FROM room_state_v1').fetchone()[0]),10000)
        self.assertEqual(len(target._load(self.key)[1]['room']['questions']),80)

    def test_large_duel_reviews_stay_in_main_history_not_replay_or_ack_copies(self):
        from backend.room_receipts import compact_ack
        target=store();self.addCleanup(target.db.close)
        state=duel()
        for question in state['room']['questions']:question['sampleDiagram']='x'*65000
        state['room'].update(index=19,resolved=True,nextAt=NOW/1000+1)
        state['room']['players'][state['members']['2']['token']]['hp']=0
        target.initialize('qa','duel',RID,state,[ACTOR,OTHER])
        response=target.command(self.key,ACTOR,'synthetic-large-finish',0,{'action':'next'},self.engine.command,NOW+1001)
        self.assertEqual(len(response['room']['result']['review']),20)
        self.assertEqual(response['room']['result']['points'],0,'Unacknowledged reward was published')
        self.assertEqual(response,target.command(self.key,ACTOR,'synthetic-large-finish',0,{'action':'next'},self.engine.command,NOW+1002))
        self.assertLess(target.db.execute("SELECT length(response) FROM room_commands_v1 WHERE actor!='system'").fetchone()[0],10000)
        event=target.pending(self.key)[0]
        full={'eventId':event['eventId'],'accepted':True,'results':{'1':{**response['room']['result'],'points':2},'2':response['room']['result']}}
        self.assertGreater(len(packed(full)),2*1024*1024)
        ack=compact_ack(full)
        self.assertLess(len(packed(ack)),10000)
        target.acknowledge(self.key,event['eventId'],event['signature'],ack)
        confirmed=target.read(self.key,ACTOR,self.engine.view,NOW+2000,settled_view=self.engine.decorate)
        self.assertEqual(confirmed['room']['result']['points'],2)
        self.assertEqual(len(confirmed['room']['result']['review']),20)
        self.assertNotIn('settlementPending',confirmed['room']['result'])

    def test_second_object_cannot_access_first_room(self):
        other = store()
        self.addCleanup(other.db.close)
        with self.assertRaises(RoomError) as error:
            other.read(self.key, ACTOR, self.engine.view, NOW)
        self.assertEqual(error.exception.status, 403)
        self.assertIsNotNone(self.store.read(self.key, ACTOR, self.engine.view, NOW))

    def test_wrong_tenant_or_game_is_rejected(self):
        for key in (identity('other', 'duel', RID), identity('qa', 'capture_flag', RID)):
            with self.assertRaises(RoomError) as error:
                self.store.read(key, ACTOR, self.engine.view, NOW)
            self.assertEqual(error.exception.status, 403)

    def test_retry_returns_exact_original_response_without_second_mutation(self):
        body = {'action': 'answer', 'index': 0, 'answer': '2'}
        first = self.command(body)
        replay = self.command(body, now=NOW + 5500)
        self.assertEqual(first, replay)
        self.assertEqual(first['revision'], 1)
        self.assertEqual(self.store.db.execute('SELECT revision FROM room_state_v1').fetchone()[0], 1)

    def test_changed_payload_with_same_key_rejected(self):
        self.command({'action': 'answer', 'index': 0, 'answer': '2'})
        with self.assertRaises(RoomError) as error:
            self.command({'action': 'answer', 'index': 0, 'answer': '3'})
        self.assertEqual(error.exception.status, 409)

    def test_stale_revision_cannot_override_newer_answer(self):
        self.command({'action': 'answer', 'index': 0, 'answer': '2'})
        with self.assertRaises(RoomError) as error:
            self.command({'action': 'leave'}, key='synthetic-command2')
        self.assertEqual(error.exception.status, 409)

    def test_revoked_actor_cannot_replay_old_response(self):
        body = {'action': 'state'}
        self.command(body)
        self.store.revoke(self.key, ACTOR)
        with self.assertRaises(RoomError) as error:
            self.command(body)
        self.assertEqual(error.exception.status, 403)

    def test_generation_mismatch_rejected(self):
        with self.assertRaises(RoomError):
            self.command({'action': 'state'}, actor={**ACTOR, 'generation': 'f' * 32})

    def test_room_initialization_retry_cannot_reset_progress(self):
        self.command({'action': 'answer', 'index': 0, 'answer': '2'})
        self.assertTrue(self.store.initialize('qa', 'duel', RID, self.state, [ACTOR, OTHER])['replayed'])
        self.assertEqual(self.store.db.execute('SELECT revision FROM room_state_v1').fetchone()[0], 1)
        changed = deepcopy(self.state)
        changed['room']['public'] = True
        with self.assertRaises(RoomError):
            self.store.initialize('qa', 'duel', RID, changed, [ACTOR, OTHER])

    def test_crash_after_event_insert_rolls_back_state_outbox_and_command(self):
        def broken(state, actor, body, now):
            state['room']['status'] = 'finished'
            self.store._enqueue(self.key, self.engine.event(state))
            raise RuntimeError('synthetic crash before commit')
        with self.assertRaises(RuntimeError):
            self.store.command(self.key, ACTOR, 'synthetic-command1', 0, {}, broken, NOW)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM room_outbox_v1').fetchone()[0], 0)
        self.assertEqual(self.store.db.execute('SELECT revision FROM room_state_v1').fetchone()[0], 0)
        self.assertEqual(self.store.read(self.key, ACTOR, self.engine.view, NOW)['room']['status'], 'playing')

    def test_terminal_event_is_durable_and_acknowledged_once(self):
        self.command({'action': 'leave'})
        pending = self.store.pending(self.key)
        self.assertEqual(len(pending), 1)
        event = pending[0]
        receipt = {'accepted': True, 'eventId':event['eventId'], 'applied': 1}
        for _ in range(2):
            self.store.acknowledge(self.key, event['eventId'], event['signature'], receipt)
        self.assertEqual(self.store.pending(self.key), [])
        with self.assertRaises(RoomError):
            self.store.acknowledge(self.key, event['eventId'], event['signature'], {'applied': 2})

    def test_duplicate_alarm_keeps_terminal_event_stable(self):
        self.command({'action': 'leave'})
        event = self.store.pending(self.key)
        for _ in range(3):
            self.store.advance(self.key, self.engine.advance, NOW + 9999999)
        self.assertEqual(self.store.pending(self.key), event)
        self.assertEqual(self.store.db.execute('SELECT revision FROM room_state_v1').fetchone()[0], 1)

    def test_alarm_mutation_increments_revision_after_in_place_engine_change(self):
        self.store.advance(self.key, self.engine.advance, NOW + 64000)
        self.assertEqual(self.store.db.execute('SELECT revision FROM room_state_v1').fetchone()[0], 1)

    def test_restart_roundtrip_preserves_answer_keys_and_battle(self):
        self.command({'action': 'answer', 'index': 0, 'answer': '2'})
        restarted = RoomStore(self.store.db, self.store.transaction)
        result = restarted.read(self.key, ACTOR, self.engine.view, NOW + 5000)
        self.assertEqual(result['room']['battle']['correct'], 1)
        self.assertEqual(result['room']['battle']['answer'], '2')
        self.store.advance(self.key, self.engine.advance, NOW + 7100)
        self.command({'action': 'leave'}, revision=2, key='synthetic-command2', now=NOW + 7200)
        review = restarted.read(self.key, ACTOR, self.engine.view, NOW + 8000)['room']['result']['review']
        self.assertEqual(review[0]['myAnswer'], '2')

    def test_active_views_do_not_disclose_future_questions_or_answers(self):
        result = self.store.read(self.key, ACTOR, self.engine.view, NOW + 4000)['room']
        questions = result['battle']['questions']
        self.assertNotIn('answer', questions[0])
        self.assertNotIn('text', questions[1])
        self.assertNotIn('token', packed(result))

    def test_alarm_due_uses_defense_boundary(self):
        self.command({'action': 'answer', 'index': 0, 'answer': '2'})
        _, state = self.store._load(self.key)
        self.assertEqual(self.engine.due(state), NOW + 7000)

    def test_warm_reads_do_not_refetch_immutable_question_payload(self):
        self.store.read(self.key, ACTOR, self.engine.view, NOW + 4000)
        statements = []
        self.store.db.set_trace_callback(statements.append)
        for _ in range(100):
            self.store.read(self.key, ACTOR, self.engine.view, NOW + 4000)
        self.store.db.set_trace_callback(None)
        self.assertFalse(any('room_questions_v1' in s for s in statements))
        raw = self.store.db.execute('SELECT payload FROM room_state_v1').fetchone()[0]
        self.assertNotIn('synthetic-19', raw)
        self.assertNotIn('questions', json.loads(raw)['room'])

    def test_cold_question_pin_mismatch_fails_closed(self):
        self.store.db.execute('UPDATE room_questions_v1 SET signature=?', ('f' * 64,))
        self.store.db.commit()
        restarted = RoomStore(self.store.db, self.store.transaction)
        with self.assertRaises(RoomError) as error:
            restarted.read(self.key, ACTOR, self.engine.view, NOW + 4000)
        self.assertEqual(error.exception.status, 503)

    def test_presence_writes_coalesce_without_changing_gameplay_revision(self):
        before = self.store.db.total_changes
        for n in range(1, 40):
            self.store.read(self.key, ACTOR, self.engine.view, NOW + n * 1000, presence=self.engine.touch)
        self.assertEqual(self.store.db.total_changes, before)
        result = self.store.read(self.key, ACTOR, self.engine.view, NOW + 50000, presence=self.engine.touch)
        self.assertEqual(self.store.db.total_changes, before + 1)
        self.assertEqual(result['revision'], 0)

    def test_identity_does_not_accept_arbitrary_object_names(self):
        for tenant, game, rid in [('../qa', 'duel', RID), ('qa', 'unknown', RID), ('qa', 'duel', 'all-rooms')]:
            with self.assertRaises(RoomError):
                identity(tenant, game, rid)


if __name__ == '__main__':
    unittest.main()
