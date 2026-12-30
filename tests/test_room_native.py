import tempfile
import unittest
from pathlib import Path
from backend.room_native import NativeRooms
from test_room_runtime import duel, NOW, RID, ACTOR, OTHER


class NativeRoomTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1] / 'tmp_test'
        root.mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix='synthetic-native-rooms-', dir=root)
        self.addCleanup(self.directory.cleanup)
        self.now = NOW + 4000
        self.manager = NativeRooms(self.directory.name, 'qa', clock=lambda: self.now)
        self.addCleanup(self.manager.close)
        self.base = {'tenant': 'qa', 'game': 'duel', 'roomId': RID}
        self.key = 'qa:duel:' + RID
        self.manager.call('initialize_room', {**self.base, 'snapshot': duel(), 'admissions': [ACTOR, OTHER]})

    def test_new_manager_recovers_pending_deadline_and_answer(self):
        self.manager.call('command_room', {**self.base, 'actor': ACTOR, 'commandId': 'synthetic-command1',
                                          'expectedRevision': 0, 'body': {'action': 'answer', 'index': 0, 'answer': '3'}})
        restarted = NativeRooms(self.directory.name, 'qa', clock=lambda: self.now)
        self.addCleanup(restarted.close)
        value = restarted.call('read_room', {**self.base, 'actor': ACTOR})
        self.assertEqual(value['room']['battle']['answer'], '3')
        self.assertIn(self.key, restarted.deadlines)

    def test_account_bridge_runs_without_room_transaction_open(self):
        delivered = []
        def bridge(event):
            # A second independent connection obtains the Room writer during
            # delivery: holding the Room transaction across Main IO would fail.
            with self.manager._open(self.key) as store:
                store.db.execute('BEGIN IMMEDIATE')
                store.db.rollback()
            delivered.append(event['eventId'])
            return {'eventId': event['eventId'], 'accepted': True, 'results': {}}
        self.manager.settle = bridge
        self.manager.call('command_room', {**self.base, 'actor': ACTOR, 'commandId': 'synthetic-command1',
                                          'expectedRevision': 0, 'body': {'action': 'leave'}})
        self.assertEqual(len(delivered), 1)
        self.manager.after(self.key)
        self.assertEqual(len(delivered), 1)

    def test_outage_retry_deadline_survives_restart(self):
        self.manager.call('command_room', {**self.base, 'actor': ACTOR, 'commandId': 'synthetic-command1',
                                          'expectedRevision': 0, 'body': {'action': 'leave'}})
        restarted = NativeRooms(self.directory.name, 'qa', clock=lambda: self.now)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.deadlines[self.key], self.now + 1000)

    def test_private_invite_is_resolvable_but_not_publicly_listed(self):
        # The initialized fixture is private. Metadata may resolve its invite,
        # but no waiting shard may advertise it to unrelated learners.
        state = duel()
        state['room'].update(id='b'*32, status='waiting')
        state['room']['players'].pop(state['members']['2']['token'])
        state['members'].pop('2')
        base = {**self.base, 'roomId':'b'*32}
        key = 'qa:duel:'+'b'*32
        self.manager.call('initialize_room', {**base,'snapshot':state,'admissions':[ACTOR]})
        own = self.manager.call('summary_room', base)
        code = own['code']
        value = self.manager.index.call('lookup_room', {'tenant':'qa','game':'duel','code':code})
        self.assertEqual(value['room']['roomKey'], key)
        from backend.room_directory import BUCKETS
        for bucket in range(BUCKETS):
            listed = self.manager.index.call('list_rooms', {'tenant':'qa','game':'duel','grade':5,'pool':'legacy','bucket':bucket})
            self.assertEqual(listed['rooms'], [])
        self.assertNotIn('questions', own)
        self.assertNotIn('members', own)

    def test_directory_outage_retries_after_restart_without_account_database(self):
        original = self.manager.index.call
        def offline(*_):
            raise OSError('synthetic directory unavailable')
        self.manager.index.call = offline
        self.manager.call('command_room', {**self.base, 'actor':ACTOR, 'commandId':'synthetic-listing-leave',
                                          'expectedRevision':0, 'body':{'action':'leave'}})
        restarted = NativeRooms(self.directory.name, 'qa', clock=lambda:self.now)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.deadlines[self.key], self.now+1000)
        self.now += 1000
        restarted.advance(self.key)
        own = restarted.call('summary_room', self.base)
        entry = restarted.index.call('lookup_room', {'tenant':'qa','game':'duel','code':own['code']})['room']
        self.assertEqual(entry['status'], 'finished')
        self.manager.index.call = original


if __name__ == '__main__':
    unittest.main()
