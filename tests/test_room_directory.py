import sqlite3
import unittest
from backend.room_directory import RoomDirectoryStore, waiting_key, invite_key
from backend.room_protocol import RoomError


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        def tx(callback):
            with self.db:
                return callback()
        self.store = RoomDirectoryStore(self.db, tx)
        self.store.install()

    @staticmethod
    def entry(number=1, **changes):
        return {'roomKey': f'qa:duel:{number:032x}', 'code': f'{number:06X}', 'game': 'duel',
                'grade': 5, 'pool': 'synthetic', 'status': 'waiting', 'humans': 1,
                'capacity': 2, 'createdAt': number, 'expiresAt': 9999999, 'revision': 1, **changes}

    def test_shard_keys_are_deterministic_and_tenant_pool_grade_isolated(self):
        a = waiting_key('qa', 'duel', 5, 'synthetic', 1)
        self.assertEqual(a, waiting_key('qa', 'duel', 5, 'synthetic', 1))
        for args in [('other', 'duel', 5, 'synthetic', 1), ('qa', 'duel', 4, 'synthetic', 1), ('qa', 'duel', 5, 'other', 1), ('qa', 'duel', 5, 'synthetic', 2)]:
            self.assertNotEqual(a, waiting_key(*args))
        self.assertEqual(invite_key('qa', 'duel', 'ABC123'), invite_key('qa', 'duel', 'ABC123'))

    def test_listing_is_bounded_and_keyset_pages_do_not_skip_equal_timestamps(self):
        for n in range(1, 64):
            self.store.publish(self.entry(n, createdAt=1))
        cursor, rooms = None, []
        for _ in range(4):
            page = self.store.waiting('duel', 5, 'synthetic', 10, cursor)
            self.assertLessEqual(len(page['rooms']), 25)
            rooms.extend(r['roomKey'] for r in page['rooms'])
            cursor = page['nextCursor']
            if cursor is None:
                break
        self.assertEqual(len(rooms), 63)
        self.assertEqual(len(set(rooms)), 63)

    def test_stale_update_cannot_reopen_finished_room(self):
        self.store.publish(self.entry())
        self.store.publish(self.entry(status='finished', revision=3))
        self.assertFalse(self.store.publish(self.entry(revision=2))['accepted'])
        self.assertEqual(self.store.waiting('duel', 5, 'synthetic', 10)['rooms'], [])

    def test_same_revision_different_state_is_rejected(self):
        self.store.publish(self.entry())
        with self.assertRaises(RoomError):
            self.store.publish(self.entry(humans=2))

    def test_invite_collision_cannot_steal_existing_room(self):
        self.store.publish(self.entry())
        with self.assertRaises(RoomError):
            self.store.publish(self.entry(2, code='000001'))
        self.assertEqual(self.store.lookup('000001')['roomKey'], self.entry()['roomKey'])

    def test_full_expired_private_pool_or_other_grade_excluded(self):
        for entry in [self.entry(1, humans=2), self.entry(2, expiresAt=9), self.entry(3, pool='other'), self.entry(4, grade=4)]:
            self.store.publish(entry)
        self.assertEqual(self.store.waiting('duel', 5, 'synthetic', 10)['rooms'], [])

    def test_later_revision_cannot_change_immutable_scope(self):
        self.store.publish(self.entry())
        with self.assertRaises(RoomError):
            self.store.publish(self.entry(grade=4, revision=2))

    def test_route_cannot_relabel_another_game(self):
        with self.assertRaises(RoomError):
            self.store.publish(self.entry(game='capture_flag'))


if __name__ == '__main__':
    unittest.main()
