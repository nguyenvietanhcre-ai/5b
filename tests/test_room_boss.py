"""Generated Boss decks and in-memory room DBs only."""
import json
import sqlite3
import unittest
from backend.room_boss import BossRoomStore,OBSERVER
from backend.room_protocol import identity,RoomError,fingerprint,packed
from backend.room_engine import RoomEngine
from backend.room_boss_accounts import prepare_source
from test_boss_shared_decks import questions
from test_room_runtime import NOW

EVENT={'id':'2026-12-30-toi','day':'2026-12-30','slot':'toi','boss':'Rồng Mây Con','opens_at':NOW//1000,'closes_at':NOW//1000+1800,'super':False}


class BossRoomTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
        def tx(callback):
            with self.db:return callback()
        self.store=BossRoomStore(self.db,tx);self.store.install();self.key=identity('qa','boss',EVENT['id'])
        self.source=prepare_source('synthetic-boss-v1',questions())
        self.snapshot={'game':'boss','room':{'id':EVENT['id'],'status':'open','hp':100,'event':EVENT,'decks':self.source['decks'],'revision':self.source['revision'],'sourcePool':'legacy'}}
        self.store.initialize('qa','boss',EVENT['id'],self.snapshot,[])
        for page in self.source['pages']:self.store.pin(self.key,page['grade'],page['start'],page['questions'])
        self.actor={'studentId':1,'generation':'1'*32}
        self.profile={'name':'Mầm QA','grade':5,'mascot':'sprout','xp':0}
        self.store.admit(self.key,self.actor,self.profile,None,NOW)

    def read(self,actor=None,now=NOW):return self.store.read(self.key,actor or self.actor,None,now)['room']

    def command(self,action,now=NOW,**body):
        command='synthetic-boss-'+str(now)+'-'+action
        return self.store.command(self.key,self.actor,command,None,{'action':action,**body},None,now,legacy=True)

    def test_no_accounts_and_shared_global_hp_across_five_grades(self):
        for sid in range(2,7):
            self.store.admit(self.key,{'studentId':sid,'generation':f'{sid:032x}'},{**self.profile,'grade':(sid-2)%5+1},None,NOW)
        names={r[0]for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn('accounts',names);self.assertNotIn('student_companions',names);self.assertNotIn('boss_rewards',names)
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_events').fetchone()[0],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_decks').fetchone()[0],5)
        question=self.read()['question'];self.assertNotIn('answer',question)
        self.command('answer',questionId=question['id'],requestKey='synthetic-answer-001',answer='2')
        observer={'studentId':99,'generation':OBSERVER,'grade':1}
        view=self.read(observer);self.assertEqual(view['hp'],99);self.assertIsNone(view['question'])
        with self.assertRaises(RoomError):self.store.command(self.key,observer,'synthetic-forged-command',None,{'action':'advance'},None,NOW,legacy=True)

    def test_answer_replay_delay_and_pinned_deck_survive_reconstruction(self):
        first=self.read();body={'questionId':first['question']['id'],'requestKey':'synthetic-answer-001','answer':'2'}
        one=self.command('answer',**body);two=self.command('answer',**body)
        self.assertEqual(one['answer'],two['answer']);self.assertEqual(self.read()['hp'],99)
        self.assertEqual(one['room']['questionStartsAt'],NOW+3000)
        with self.assertRaises(RoomError):self.command('answer',now=NOW+1000,questionId=one['room']['question']['id'],requestKey='synthetic-answer-002',answer='2')
        reloaded=BossRoomStore(self.db,self.store.transaction)
        self.assertEqual(reloaded.read(self.key,self.actor,None,NOW+3000)['room']['question'],one['room']['question'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_answers').fetchone()[0],1)

    def test_leave_and_rejoin_new_generation_keep_thirty_question_progress(self):
        q=self.read()['question'];self.command('answer',questionId=q['id'],requestKey='synthetic-answer-001',answer='2')
        self.command('leave',NOW+100)
        with self.assertRaises(RoomError)as error:
            self.command('answer',questionId=q['id'],requestKey='synthetic-answer-001',answer='2')
        self.assertEqual(error.exception.status,403)
        observer={**self.actor,'generation':OBSERVER,'grade':5}
        self.assertIsNone(self.read(observer)['question'])
        new={**self.actor,'generation':'2'*32}
        self.store.admit(self.key,new,self.profile,None,NOW+4000)
        self.assertEqual(self.read(new,NOW+4000)['submitted'],1)
        with self.assertRaises(RoomError):self.read(self.actor)

    def test_alarm_deadlines_match_original_thirty_minute_window_without_reset(self):
        self.store.advance(self.key,None,NOW+1799*1000)
        view=self.read(now=NOW+1799*1000)
        self.assertEqual(view['timedOut'],28)
        self.assertEqual(view['issued'],29)
        before=self.db.total_changes
        self.store.advance(self.key,None,NOW+1799*1000)
        self.assertEqual(self.db.total_changes,before)
        self.store.advance(self.key,None,NOW+1800*1000)
        self.assertEqual(self.read(now=NOW+1800*1000)['status'],'expired')

    def test_immutable_final_pages_order_retry_and_retention(self):
        # Direct generated rows exercise a page boundary without 201 HTTP logins.
        for sid in range(2,203):
            self.db.execute('INSERT INTO boss_members(event_id,student_id,grade)VALUES(?,?,5)',(EVENT['id'],sid))
            self.db.execute('INSERT INTO room_members_v1 VALUES(?,?,0)',(sid,f'{sid:032x}'))
        self.db.commit();now=NOW+1800*1000
        self.store.advance(self.key,None,now)
        pages=[]
        while self.store.pending(self.key):
            event=self.store.pending(self.key)[0];pages.append(event)
            self.assertLess(len(packed(event).encode()),100000)
            self.assertLessEqual(len(event['payload']['members']),200)
            with self.assertRaises(RoomError):self.store.acknowledge(self.key,event['eventId'],event['signature'],{'accepted':False},now=now)
            receipt={'accepted':True,'eventId':event['eventId'],'results':{},'historyReady':event['payload']['final']}
            self.store.acknowledge(self.key,event['eventId'],event['signature'],receipt,now=now)
            self.store.acknowledge(self.key,event['eventId'],event['signature'],receipt,now=now+1)
        self.assertEqual([len(p['payload']['members'])for p in pages],[200,2,0])
        self.assertFalse(self.read(now=now)['settlementPending'])
        from backend.room_store import RETENTION_MS
        self.assertIsNone(self.store.retain(self.key,now+RETENTION_MS))
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_decks').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_members').fetchone()[0],202)

    def test_changed_pin_and_bootstrap_cannot_change_existing_event(self):
        page=self.source['pages'][0];changed=[{**page['questions'][0],'answer':'999'}]
        with self.assertRaises(RoomError):self.store.pin(self.key,page['grade'],0,changed)
        changed=json.loads(packed(self.snapshot));changed['room']['revision']='other'
        with self.assertRaises(RoomError):self.store.initialize('qa','boss',EVENT['id'],changed,[])

    def test_public_common_matches_owned_board_without_private_fields(self):
        from backend.boss_packets import packet
        question=self.read()['question'];self.command('answer',questionId=question['id'],requestKey='synthetic-common-answer',answer='2')
        common=json.loads(packet(self.store.common(self.key,NOW),1,5))['common'];owned=self.read()
        for name in ('hp','playersOnline','leaderboard','leaderboardGrade','gradeRank'):
            self.assertEqual(common[name],owned[name])
        forbidden={'sid','studentId','question','answer','token','claimId','rewardXp','requestKey'}
        def inspect(value):
            if isinstance(value,dict):
                self.assertFalse(forbidden.intersection(value))
                for item in value.values():inspect(item)
            elif isinstance(value,list):
                for item in value:inspect(item)
        inspect(common)
        plan=self.db.execute('EXPLAIN QUERY PLAN SELECT (MIN(current_issued)+60)*1000 FROM boss_members WHERE current_id IS NOT NULL').fetchall()
        self.assertTrue(any('boss_room_due'in row[3]for row in plan))


if __name__=='__main__':unittest.main()
