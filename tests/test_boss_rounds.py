import json
import sqlite3
import unittest
from backend import boss_core, boss_events


class BossRoundClockTests(unittest.TestCase):
    def test_approved_schedule_boundaries_and_no_five_minute_rotation(self):
        from datetime import datetime,timedelta
        for day in (14,19,20):
            date=datetime(2026,12,day,tzinfo=boss_core.VN).date()
            slots=boss_core.slots(date)
            self.assertEqual(len(slots),1 if day==14 else 2)
            for slot in slots:
                start,end=slot['opens_at'],slot['closes_at']
                self.assertIsNone(boss_events._window(start-1)[0])
                self.assertEqual(boss_events._window(start)[0]['id'],slot['id'])
                self.assertEqual(boss_events._window(start+301)[0]['id'],slot['id'])
                self.assertEqual(boss_events._window(end-1)[0]['id'],slot['id'])
                current,next_slot=boss_events._window(end)
                self.assertIsNone(current)
                self.assertGreater(next_slot['opens_at'],end)
                self.assertEqual(end-start,1200 if day==14 else 1800)
        midnight=int(datetime(2026,12,20,0,0,tzinfo=boss_core.VN).timestamp())
        current,following=boss_events._window(midnight)
        self.assertIsNone(current)
        self.assertEqual(datetime.fromtimestamp(following['opens_at'],boss_core.VN).hour,9)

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
