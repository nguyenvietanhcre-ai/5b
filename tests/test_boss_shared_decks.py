import contextlib
import json
import secrets
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import boss_core as core, boss_decks as decks, boss_events, platform_api as api
from backend.arena import Arena
from backend.database import initialize
from backend.group_games import GroupGames
from test_arena_penalties import Client


def questions():
    return [{'id':f'qa-{g}-{i}','revision':1,'grade':g,'purpose':'boss','text':f'[QA] Khối {g}, câu {i}: 1+1?',
             'answer':'2','responseMode':'choice','options':['1','2','3','4'],'tier':'free',
             'choiceRationales':['Bỏ quên một số hạng 1.','Cộng đúng hai số 1.','Đếm thêm một đơn vị.','Nhầm hai số 1 thành hai số 2.'],
             'reviewStatus':'approved','topicTitle':str(i%6),'sourceLevel':i%3} for g in range(1,6) for i in range(40)]


class SharedDeckCoreTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
        self.db.executescript(core.SCHEMA)
        self.db.executescript('''ALTER TABLE boss_events ADD COLUMN bank_revision TEXT;
            ALTER TABLE boss_events ADD COLUMN deck_mode INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE boss_members ADD COLUMN answer_seconds INTEGER NOT NULL DEFAULT 0;
            CREATE TABLE boss_decks(event_id TEXT,grade INTEGER,bank_revision TEXT,sha256 TEXT,payload_json TEXT,PRIMARY KEY(event_id,grade));
            CREATE TABLE boss_timeouts(event_id TEXT,student_id INTEGER,ordinal INTEGER,question_id TEXT,expired_at INTEGER,PRIMARY KEY(event_id,student_id,ordinal));''')
        self.event={'id':'e','boss':'Boss','day':'2026-12-06','slot':'test','opens_at':0,'closes_at':1800}
        core.ensure_event(self.db,self.event,1000,'qa-v1');decks.create(self.db,'e','qa-v1',questions())

    def test_hundred_students_five_grades_share_exact_deck_and_order(self):
        for sid in range(1,101):
            grade=(sid-1)%5+1;core.join(self.db,'e',sid,grade,1)
            q=core.issue(self.db,'e',sid,None,1)
            self.assertEqual(q['id'],decks.load(self.db,'e',grade)[0]['id'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_decks').fetchone()[0],5)
        self.assertTrue(all(len(decks.load(self.db,'e',g))==30 for g in range(1,6)))

    def test_timeout_consumes_slot_and_cannot_skip_beyond_thirty(self):
        core.join(self.db,'e',1,5,1);first=core.issue(self.db,'e',1,None,1)
        second=core.issue(self.db,'e',1,None,62)
        self.assertNotEqual(first['id'],second['id'])
        self.assertEqual(self.db.execute('SELECT answer_seconds FROM boss_members').fetchone()[0],60)
        now=64
        for i in range(29):
            q=core.issue(self.db,'e',1,None,now)
            core.answer(self.db,'e',1,f'answer-{i:04}',q['id'],'wrong',now,lambda *_:False)
            now+=4
        self.assertIsNone(core.issue(self.db,'e',1,None,now))
        row=self.db.execute('SELECT * FROM boss_members').fetchone()
        self.assertEqual((row['resolved'],row['submitted'],row['timed_out'],row['issued']),(30,29,1,30))

    def test_away_deadlines_resume_without_reset_or_duplicate_timeouts(self):
        core.join(self.db,'e',1,5,1);core.issue(self.db,'e',1,None,1)
        q=core.issue(self.db,'e',1,None,250)
        row=self.db.execute('SELECT * FROM boss_members').fetchone()
        self.assertEqual((row['resolved'],row['current_issued']),(4,253))
        self.assertEqual(q['id'],decks.load(self.db,'e',5)[4]['id'])
        changes=self.db.total_changes;core.issue(self.db,'e',1,None,251)
        self.assertEqual(changes,self.db.total_changes)

    def test_snapshot_survives_bank_change_and_detects_corruption(self):
        before=decks.load(self.db,'e',5)
        decks.create(self.db,'e','qa-v2',list(reversed(questions())))
        self.assertEqual(before,decks.load(self.db,'e',5))
        self.db.execute("UPDATE boss_decks SET payload_json='[]' WHERE grade=5")
        with self.assertRaises(ValueError):decks.load(self.db,'e',5)

    def test_dead_boss_never_issues_another_question(self):
        core.join(self.db,'e',1,5,1);core.issue(self.db,'e',1,None,1)
        self.db.execute("UPDATE boss_events SET hp=0,status='defeated' WHERE id='e'")
        self.assertIsNone(core.issue(self.db,'e',1,None,2))

    def test_unchanged_group_snapshot_causes_no_update(self):
        self.db.execute('CREATE TABLE group_game_rooms(id TEXT,status TEXT,payload_json TEXT,updated_at INTEGER)')
        room={'id':'r','status':'playing','round':1};payload=api.packed(room)
        self.db.execute('INSERT INTO group_game_rooms VALUES(?,?,?,0)',('r','playing',payload))
        changes=self.db.total_changes;trace=[];self.db.set_trace_callback(trace.append)
        for i in range(30):GroupGames._save(self.db,room,i)
        self.assertEqual(changes,self.db.total_changes)
        self.assertFalse(any(s.startswith('UPDATE') for s in trace))
        room['round']=2;GroupGames._save(self.db,room,31)
        self.assertEqual(self.db.execute('SELECT updated_at FROM group_game_rooms').fetchone()[0],31)

    def test_simultaneous_source_preparation_is_coalesced(self):
        import concurrent.futures
        @contextlib.contextmanager
        def connection(*_):yield self.db
        with patch.object(api,'connect',connection),patch.object(boss_events,'_bank',return_value=('qa',questions())) as load:
            with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
                result=list(pool.map(lambda _:boss_events._prepare_source('one-qa-database','same-event','qa'),range(20)))
        self.assertEqual(load.call_count,1)
        self.assertTrue(all(r==result[0] for r in result))


class SharedDeckApiTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'qa.sqlite3';initialize(self.path);api.seed_catalog(self.path)
        self.now=int(__import__('datetime').datetime(2026,12,14,19,31,tzinfo=core.VN).timestamp());self.server=SimpleNamespace(database_path=self.path,review_upgrades=True,arena=Arena(),boss_clock=lambda:self.now)
        self.clients=[]
        for _ in range(2):
            c=Client(self.server);c.call('auth/register',{'login':'boss-'+secrets.token_hex(6),'password':secrets.token_urlsafe(18),'name':'Bạn QA','birthYear':api.academic()[0]-10});self.clients.append(c)
        with api.connect(self.path,True) as db:
            db.execute("INSERT INTO staff_users(id,login,full_name,password_hash,role,status,created_at) VALUES(1,'qa','QA','x','admin','active','2026-01-01')")
            from backend.boss_bank import activate
            activate(db,db.execute('SELECT * FROM staff_users').fetchone(),{'revision':'qa-bank','questions':questions()})

    def join(self,c,i):return c.call('boss/join',{'requestKey':'join-qa-'+str(i)})

    def test_get_state_never_builds_bank_or_writes(self):
        self.join(self.clients[0],1)
        original=api.connect;commands=[];writes=[]
        @contextlib.contextmanager
        def traced(*args,**kwargs):
            with original(*args,**kwargs) as db:
                before=db.total_changes;db.set_trace_callback(commands.append)
                yield db
                writes.append(db.total_changes-before)
        with patch.object(api,'connect',traced),patch.object(boss_events,'_bank',side_effect=AssertionError('State rebuilt bank')):
            for _ in range(10):self.clients[0].call('boss/state')
        self.assertEqual(sum(writes),0)
        self.assertLess(len(commands),400)

    def test_two_students_same_question_replay_and_kill_stop_everyone(self):
        with patch.object(boss_events,'HP_WEEKDAY',1),patch.object(boss_events,'HP_WEEKEND',1):
            a=self.join(self.clients[0],1);b=self.join(self.clients[1],2)
        self.assertEqual(a['event']['question'],b['event']['question'])
        self.assertEqual(a['event']['deckHash'],b['event']['deckHash'])
        self.assertNotIn('answer',a['event']['question'])
        body={'eventId':a['event']['id'],'claimId':a['gameClaim']['claimId'],'requestKey':'answer-qa-0001','questionId':a['event']['question']['id'],'answer':'2'}
        first=self.clients[0].call('boss/answer',body)
        self.assertEqual(first['event']['status'],'defeated');self.assertIsNone(first['event']['question'])
        with api.connect(self.path) as db:xp=db.execute('SELECT sum(xp) FROM boss_rewards').fetchone()[0]
        again=self.clients[0].call('boss/answer',body);self.assertTrue(again['answer']['replayed'])
        with api.connect(self.path) as db:self.assertEqual(xp,db.execute('SELECT sum(xp) FROM boss_rewards').fetchone()[0])
        with self.assertRaises(api.APIError):self.clients[1].call('boss/answer',{**body,'claimId':b['gameClaim']['claimId'],'requestKey':'answer-qa-0002'})

    def test_expiration_changes_progress_only_in_mutation_not_get(self):
        a=self.join(self.clients[0],1);self.now+=61
        state=self.clients[0].call('boss/state');self.assertEqual(state['event']['resolved'],0)
        result=self.clients[0].call('boss/advance',{'eventId':a['event']['id'],'claimId':a['gameClaim']['claimId']})
        self.assertEqual(result['event']['resolved'],1);self.assertEqual(result['event']['timedOut'],1)
        self.assertNotEqual(result['event']['question']['id'],a['event']['question']['id'])

    def test_existing_snapshot_survives_active_bank_retirement(self):
        a=self.join(self.clients[0],1)
        with api.connect(self.path,True) as db:db.execute('UPDATE boss_banks SET active=0')
        b=self.join(self.clients[1],2)
        self.assertEqual(a['event']['deckHash'],b['event']['deckHash'])
        self.assertTrue(self.clients[1].call('boss/state')['sourceReady'])

    def test_other_claim_cannot_advance_another_student(self):
        a=self.join(self.clients[0],1);b=self.join(self.clients[1],2)
        with self.assertRaises(api.APIError):self.clients[1].call('boss/advance',{'eventId':a['event']['id'],'claimId':a['gameClaim']['claimId']})
        self.assertEqual(self.clients[1].call('boss/state')['event']['question'],b['event']['question'])

    def test_resume_stays_available_after_source_namespace_changes(self):
        first=self.join(self.clients[0],1)
        with api.connect(self.path,True) as db:db.execute("UPDATE game_claims SET source_pool='previous-source-namespace' WHERE room_id=?",(first['event']['id'],))
        state=self.clients[0].call('boss/state')
        self.assertTrue(state['gameClaim']['sourceAvailable'])
        self.assertEqual(state['event']['question'],first['event']['question'])


    def test_off_hours_reject_join_and_keep_shared_previous_board_for_nonparticipant(self):
        with patch.object(boss_events,'HP_WEEKDAY',1):
            first=self.join(self.clients[0],1)
        event=first['event'];body={'eventId':event['id'],'claimId':first['gameClaim']['claimId'],
            'requestKey':'closed-board-001','questionId':event['question']['id'],'answer':'2'}
        result=self.clients[0].call('boss/answer',body)
        self.assertEqual(result['event']['status'],'defeated')
        with self.assertRaises(api.APIError):self.join(self.clients[1],2)
        self.now=event['closesAt']//1000+1
        waiting=self.clients[1].call('boss/state')
        self.assertIsNone(waiting['current']);self.assertIsNone(waiting['event'])
        self.assertIsNone(waiting['recent'])
        self.assertEqual(waiting['previousBoard']['id'],event['id'])
        self.assertEqual(len(waiting['previousBoard']['leaderboard']),1)
        with self.assertRaises(api.APIError):self.join(self.clients[1],3)
        # Acknowledged answers remain idempotently replayable after the window closes.
        replay=self.clients[0].call('boss/answer',body)
        self.assertTrue(replay['answer']['replayed'])

    def test_opening_get_does_not_create_event_and_off_hours_do_not_prepare_bank(self):
        state=self.clients[0].call('boss/state')
        self.assertIsNotNone(state['current']);self.assertIsNone(state['event'])
        self.now=state['current']['closes_at']
        with patch.object(boss_events,'_prepare_source',side_effect=AssertionError('Cold work outside hours')):
            with self.assertRaises(api.APIError):self.join(self.clients[0],1)
        state=self.clients[0].call('boss/state')
        self.assertIsNone(state['event'])
        self.assertGreater(state['next']['opens_at'],self.now)
