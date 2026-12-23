import os,sqlite3,unittest
from datetime import datetime,timedelta
from unittest.mock import patch
from backend import boss_core as core,boss_events

class HourlyBossLocalTests(unittest.TestCase):
    def test_disabled_and_unrecognized_values_keep_approved_schedule(self):
        for value in ('','0','true'):
            with self.subTest(value=value),patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':value}):
                for date_text,duration,count in [('2026-12-21',1200,1),('2026-12-20',1800,2)]:
                    slots=core.slots(datetime.fromisoformat(date_text).date())
                    self.assertEqual(len(slots),count)
                    self.assertTrue(all(s['closes_at']-s['opens_at']==duration for s in slots))
                    self.assertTrue(all('test-'not in s['id']for s in slots))

    def test_each_hour_opens_exactly_at_zero_and_closes_at_thirty(self):
        with patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'1'}):
            for date_text in ['2026-12-21','2026-12-20','2026-12-31']:
                day=datetime.fromisoformat(date_text).date();slots=core.slots(day)
                self.assertEqual(len(slots),24);self.assertEqual(len({s['id']for s in slots}),24)
                for hour,slot in enumerate(slots):
                    start=datetime(day.year,day.month,day.day,hour,tzinfo=core.VN)
                    self.assertEqual(slot['opens_at'],int(start.timestamp()))
                    self.assertEqual(slot['closes_at']-slot['opens_at'],1800)
                    self.assertEqual(boss_events._window(slot['opens_at'])[0]['id'],slot['id'])
                    self.assertEqual(boss_events._window(slot['closes_at']-1)[0]['id'],slot['id'])
                    self.assertIsNone(boss_events._window(slot['closes_at'])[0])
                    self.assertIsNone(boss_events._window(slot['opens_at']-1)[0])
                    self.assertEqual(boss_events._window(slot['closes_at'])[1]['opens_at'],slot['opens_at']+3600)
                    self.assertEqual(slot['boss'],core.BOSSES[day.weekday()])

    def test_switching_mode_keeps_official_event_and_uses_new_key(self):
        day=datetime(2026,12,21).date()
        with patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'0'}):official=core.slots(day)[0]
        with patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'1'}):hourly=core.slots(day)[19]
        db=sqlite3.connect(':memory:');self.addCleanup(db.close);db.row_factory=sqlite3.Row
        db.execute('CREATE TABLE boss_events(id TEXT PRIMARY KEY,boss TEXT,day TEXT,slot TEXT,opens_at INTEGER,closes_at INTEGER,max_hp INTEGER,hp INTEGER,status TEXT,bank_revision TEXT,deck_mode INTEGER,UNIQUE(day,slot))')
        original=core.ensure_event(db,official,100,'qa-only')
        new=core.ensure_event(db,hourly,boss_events.HP_WEEKDAY,'qa-only')
        self.assertEqual((new['hp'],new['max_hp']),(100,100))
        self.assertEqual(dict(db.execute('SELECT *FROM boss_events WHERE id=?',(official['id'],)).fetchone()),dict(original))
        self.assertNotEqual(new['id'],original['id'])
        self.assertEqual(boss_events.HP_WEEKEND,100)

class HourlyBossApiTests(unittest.TestCase):
    def setUp(self):
        import test_boss_shared_decks as fixtures
        self.fixture=fixtures.SharedDeckApiTests('test_get_state_never_builds_bank_or_writes')
        self.addCleanup(self.fixture.doCleanups);self.fixture.setUp()
        self.mode=patch.dict(os.environ,{'MAM_TOAN_BOSS_TEST_HOURLY':'1'});self.mode.start();self.addCleanup(self.mode.stop)
    def clock(self,text):
        self.fixture.now=int(datetime.fromisoformat(text).replace(tzinfo=core.VN).timestamp())
    def test_state_and_join_start_at_midnight_with_100_hp(self):
        self.clock('2026-12-21T00:00:00');client=self.fixture.clients[0]
        before=client.call('boss/state');self.assertEqual(before['current']['id'],'2026-12-21-test-h00');self.assertTrue(before['sourceReady']);self.assertIsNone(before['event'])
        self.fixture.join(client,1);after=client.call('boss/state')
        self.assertTrue(after['event']['joined']);self.assertEqual(after['event']['maxHp'],100);self.assertEqual(after['event']['hp'],100)
        self.assertEqual(after['event']['closesAt']-after['event']['opensAt'],1800000)
        self.assertIsNotNone(after['event']['question'])
    def test_off_period_closes_admission_and_new_hour_has_fresh_event(self):
        self.clock('2026-12-21T00:29:59');client=self.fixture.clients[0];self.fixture.join(client,1)
        self.clock('2026-12-21T00:30:00');off=client.call('boss/state');self.assertIsNone(off['current']);self.assertEqual(off['next']['id'],'2026-12-21-test-h01')
        with self.assertRaises(boss_events.api.APIError)as e:self.fixture.join(client,2)
        self.assertEqual(e.exception.status,409)
        self.clock('2026-12-21T01:00:00');self.fixture.join(client,3);after=client.call('boss/state')
        self.assertEqual(after['event']['id'],'2026-12-21-test-h01');self.assertEqual(after['event']['hp'],100)

if __name__=='__main__':unittest.main(verbosity=2)
