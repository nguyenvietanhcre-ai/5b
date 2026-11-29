import json
import sqlite3
import unittest
from backend import boss_core, boss_events


class BossRoundClockTests(unittest.TestCase):
    def test_five_minute_rotation_keeps_thirty_minute_event_window(self):
        for now in (0, 299, 300, 599, 600, 86399):
            current, following = boss_events._window(now)
            self.assertLessEqual(current['opens_at'], now)
            self.assertGreater(following['opens_at'], now)
            self.assertEqual(following['opens_at'] - current['opens_at'], 300)
            self.assertEqual(current['closes_at'] - current['opens_at'], 1800)
        self.assertEqual(len({boss_events._window(i * 300)[0]['boss'] for i in range(7)}), 7)

    def test_cannot_answer_during_three_second_feedback_and_replay_is_safe(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript(boss_core.SCHEMA)
        db.execute('ALTER TABLE boss_members ADD COLUMN answer_seconds INTEGER NOT NULL DEFAULT 0')
        db.execute("INSERT INTO boss_events(id,boss,day,slot,opens_at,closes_at,max_hp,hp,status) VALUES('e','Boss','2026-11-29','test',0,1800,3,3,'open')")
        db.execute('INSERT INTO boss_members(event_id,student_id,grade,current_id,current_payload,current_issued) VALUES(?,?,?,?,?,?)',
                   ('e', 1, 1, 'q', json.dumps({'id':'q','answer':'2','responseMode':'choice'}), 103))
        with self.assertRaises(ValueError):
            boss_core.answer(db, 'e', 1, 'req-12345', 'q', '2', 102, lambda *_: False)
        result = boss_core.answer(db, 'e', 1, 'req-12345', 'q', '2', 103, lambda *_: False)
        self.assertTrue(result['correct'])
        self.assertEqual(result['damage'], 1)
        self.assertTrue(boss_core.answer(db, 'e', 1, 'req-12345', 'q', '2', 104, lambda *_: False)['replayed'])
