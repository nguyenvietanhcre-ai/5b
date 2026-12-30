"""Distributed settlement fault/replay tests on generated account fixtures."""
import hashlib
import json
import secrets
import sqlite3
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from backend.arena import Arena
from backend.database import initialize
from backend.platform_api import academic, seed_catalog
from backend.room_settlement import settle
from backend.room_engine import RoomEngine
from backend.room_protocol import RoomError, identity, packed, fingerprint
from test_platform_api import Client
from test_room_runtime import duel, NOW

ROOT = Path(__file__).resolve().parents[1]


class RoomSettlementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT / 'tmp_test').mkdir(exist_ok=True)
        cls.directory = tempfile.TemporaryDirectory(prefix='synthetic-room-accounts-', dir=ROOT / 'tmp_test')
        cls.path = Path(cls.directory.name) / 'generated.sqlite3'
        initialize(cls.path)
        seed_catalog(cls.path)
        server = SimpleNamespace(database_path=cls.path, review_upgrades=True, arena=Arena(), game_claim_clock=lambda:NOW)
        cls.clients = []
        for n in range(2):
            client = Client(server)
            client.call('auth/register', {'login': 'synthetic-room-' + str(n), 'password': secrets.token_urlsafe(18),
                                                'name': 'Mầm ' + str(n + 1), 'birthYear': academic()[0] - 10})
            cls.clients.append(client)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def setUp(self):
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('BEGIN')
        self.students = list(self.db.execute("SELECT id,account_id FROM students ORDER BY id LIMIT 2"))
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)

    def route(self, state, rid=None):
        rid = rid or state['room']['id']
        key = identity('synthetic', state['game'], rid)
        self.db.execute('INSERT INTO game_room_routes_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (key, state['game'], rid, state['room']['code'], 'legacy', 5, 'room-v1', 'playing', 'a' * 32, '{}', NOW))
        for sid, participant in state['members'].items():
            self.db.execute('INSERT INTO game_room_admissions_v1 VALUES(?,?,?,?,?,?,?)',
                            (key, int(sid), fingerprint([key,sid])[:32], 'active', 'admit:' + rid + ':' + sid, 'sig', packed(participant)))
        event = RoomEngine.event(state)
        return {'eventId': key + ':settlement:1', 'signature': fingerprint(event), 'payload': event}

    def duel_event(self):
        state = duel()
        members = {}
        tokens = list(state['room']['players'])
        for n, student in enumerate(self.students):
            token = tokens[n]
            state['room']['players'][token]['accountId'] = student['account_id']
            members[str(student['id'])] = {'token': token, 'accountId': student['account_id']}
        state['members'] = members
        state['room']['players'][tokens[1]]['hp'] = 0
        state['room']['status'] = 'finished'
        did = self.db.execute("INSERT INTO duels(grade_id,mode,join_code,status,difficulty,curriculum_mode,settings_json,created_at) VALUES(5,'friends',?,'active',1,'weekly','{\"runtime\":\"room-do-v1\"}','2026-12-30T00:00:00Z')", (state['room']['code'],)).lastrowid
        for slot, student in enumerate(self.students, 1):
            token = tokens[slot - 1]
            self.db.execute('INSERT INTO arena_members(room_id,token_hash,student_id,duel_id) VALUES(?,?,?,?)',
                            (state['room']['id'], hashlib.sha256(token.encode()).hexdigest(), student['id'], did))
            self.db.execute('INSERT INTO duel_players(duel_id,student_id,slot) VALUES(?,?,?)', (did, student['id'], slot))
        return self.route(state)

    def group_event(self, number=1, bot=False):
        sid = self.students[0]['id']
        rid = f'{number:032x}'
        players = [{'studentId': sid, 'name': 'Mầm Một', 'mascot': 'sprout', 'xp': 0, 'seat': 0, 'steps': 5,
                    'correct': 5, 'totalTimeMs': 1000, 'lastStepAt': NOW, 'answered': True,
                    'answerCorrect': True, 'forfeited': False}]
        for seat in range(1, 5):
            players.append({**players[0], 'studentId': -seat, 'name': 'BOT', 'seat': seat,
                            'isBot': True, 'steps': 2, 'correct': 2, 'lastStepAt': NOW - 1})
        room = {'id': rid, 'code': f'{number:08X}', 'mode': 'capture_flag', 'sourcePool': 'legacy', 'grade': 5,
                'createdAt': NOW - 5000, 'status': 'finished', 'mapIndex': 0, 'round': 5, 'target': 5,
                'players': players, 'questions': [{'id': 'synthetic-q', 'text': '1+1=?', 'answer': '2', 'responseMode': 'input'}] * 20,
                'deadline': NOW + 1, 'nextAt': None, 'rankings': [], 'winnerId': sid,
                'endReason': 'target_reached', 'sourceRevision': 'synthetic', 'hostId': sid,
                'fillAt': NOW, 'hostDecision': True, 'hasCompanions': True, 'finishedAt': NOW}
        if bot:
            room['playMode'] = 'bot'
        state = {'game': 'capture_flag', 'room': room, 'members': {str(sid): {'accountId': self.students[0]['account_id']}}}
        return self.route(state)

    def xp(self):
        return self.db.execute('SELECT xp FROM student_companions WHERE student_id=?', (self.students[0]['id'],)).fetchone()[0]

    def test_twenty_round_answer_indexes_survive_wire_hash_and_owned_review(self):
        envelope=self.duel_event()
        state=envelope['payload']['snapshot']
        state['room']['index']=19
        for player in state['room']['players'].values():
            player['answers']={n:'2' for n in range(20)}
            player['correct']=20
        event=RoomEngine.event(state)
        envelope={'eventId':envelope['eventId'],'signature':fingerprint(event),'payload':event}
        wire=json.loads(packed(envelope))
        self.assertEqual(fingerprint(wire['payload']),wire['signature'])
        self.assertEqual(fingerprint(wire['payload']['snapshot']),wire['payload']['snapshotHash'])
        receipt=settle(self.db,wire,NOW)
        review=receipt['results'][str(self.students[0]['id'])]['review']
        self.assertEqual(len(review),20)
        self.assertTrue(all(item['correct'] for item in review))

    def test_duel_award_and_lost_ack_retry_apply_exactly_once(self):
        event = self.duel_event()
        before = self.xp()
        result = settle(self.db, event, NOW)
        self.assertEqual(self.xp(), before + 2)
        self.assertEqual(settle(self.db, event, NOW + 1000), result)
        self.assertEqual(self.xp(), before + 2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM game_room_receipts_v1').fetchone()[0], 1)

    def test_settling_one_room_does_not_cancel_unrelated_legacy_duel(self):
        event = self.duel_event()
        other = self.db.execute("INSERT INTO duels(grade_id,mode,join_code,status,difficulty,curriculum_mode,settings_json,created_at) VALUES(5,'friends','LEGACY','active',1,'weekly','{\"runtime\":\"local-python\"}','2026-12-30T00:00:00Z')").lastrowid
        self.db.execute('INSERT INTO arena_members(room_id,token_hash,student_id,duel_id) VALUES(?,?,?,?)', ('f' * 32, 'f' * 64, self.students[0]['id'], other))
        settle(self.db, event, NOW)
        self.assertEqual(self.db.execute('SELECT status FROM duels WHERE id=?', (other,)).fetchone()[0], 'active')

    def test_conflicting_settlement_does_not_change_applied_award(self):
        event = self.duel_event()
        settle(self.db, event, NOW)
        before = self.xp()
        changed = deepcopy(event)
        player=next(iter(changed['payload']['snapshot']['room']['players'].values()))
        player['hp']=99 if player['hp']!=99 else 98
        changed['payload']['snapshotHash'] = fingerprint(changed['payload']['snapshot'])
        changed['signature'] = fingerprint(changed['payload'])
        with self.assertRaises(RoomError):
            settle(self.db, changed, NOW)
        self.assertEqual(self.xp(), before)

    def test_unregistered_student_rejected_before_ledger_mutation(self):
        event = self.duel_event()
        event['payload']['snapshot']['members']['9999'] = {'token': 'forged'}
        event['payload']['snapshotHash'] = fingerprint(event['payload']['snapshot'])
        event['signature'] = fingerprint(event['payload'])
        with self.assertRaises(RoomError):
            settle(self.db, event, NOW)
        self.assertEqual(self.db.execute('SELECT count(*) FROM game_room_receipts_v1').fetchone()[0], 0)

    def test_group_reward_cap_applies_across_seven_room_shards(self):
        before = self.xp()
        for n in range(1, 8):
            event = self.group_event(n)
            receipt = settle(self.db, event, NOW)
            self.assertEqual(settle(self.db, event, NOW + 100), receipt)
        self.assertEqual(self.xp() - before, 20)
        self.assertEqual(self.db.execute('SELECT sum(points) FROM group_game_rewards').fetchone()[0], 20)

    def test_bot_practice_never_grants_ranked_xp(self):
        before = self.xp()
        settle(self.db, self.group_event(bot=True), NOW)
        self.assertEqual(self.xp(), before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM group_game_rewards').fetchone()[0], 0)

    def test_failure_during_xp_rolls_back_receipt_result_and_reward(self):
        event = self.duel_event()
        before = self.xp()
        self.db.execute('SAVEPOINT synthetic_before_delivery')
        self.db.execute("CREATE TEMP TRIGGER synthetic_fault BEFORE UPDATE OF xp ON student_companions BEGIN SELECT RAISE(ABORT,'synthetic-fault'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            settle(self.db, event, NOW)
        self.db.execute('ROLLBACK TO synthetic_before_delivery')
        self.db.execute('RELEASE synthetic_before_delivery')
        self.assertEqual(self.xp(), before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM game_room_receipts_v1').fetchone()[0], 0)
        settle(self.db, event, NOW)
        self.assertEqual(self.xp(), before + 2)


if __name__ == '__main__':
    unittest.main()
