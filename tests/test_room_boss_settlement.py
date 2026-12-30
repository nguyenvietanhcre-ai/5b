"""Main Boss inbox ordering, ledger atomicity and replay, all synthetic."""
import json
import sqlite3
import unittest
import secrets
from copy import deepcopy
import test_room_settlement as fixtures
from test_room_runtime import NOW
from test_room_boss import EVENT
from test_boss_shared_decks import questions
from backend import boss_core,boss_events
from backend.room_boss import BossRoomStore
from backend.room_boss_accounts import prepare_source
from backend.room_protocol import identity,packed,RoomError
from backend.room_settlement import settle


class BossMainSettlementTests(unittest.TestCase):
    tearDownClass=classmethod(fixtures.RoomSettlementTests.tearDownClass.__func__)

    @classmethod
    def setUpClass(cls):
        fixtures.RoomSettlementTests.setUpClass.__func__(cls)
        from backend.platform_api import academic
        from test_platform_api import Client
        for n in range(2):
            client=Client(cls.clients[0].server)
            client.call('auth/register',{'login':'synthetic-boss-extra-'+str(n),'password':secrets.token_urlsafe(18),'name':'Mầm Boss QA','birthYear':academic()[0]-10})
            cls.clients.append(client)

    def setUp(self):
        fixtures.RoomSettlementTests.setUp(self)
        self.students=list(self.db.execute('SELECT id,account_id FROM students ORDER BY id LIMIT 4'))

    def room(self,number,*,defeated=False):
        event={**EVENT,'id':EVENT['day']+f'-test-h{number:02d}','slot':f'test-h{number:02d}',
               'opens_at':EVENT['opens_at']+number*3600,'closes_at':EVENT['closes_at']+number*3600}
        source=prepare_source('synthetic-boss-v1',questions())
        snapshot={'game':'boss','room':{'id':event['id'],'status':'open','hp':100,'event':event,'decks':source['decks'],'revision':source['revision'],'sourcePool':'legacy'}}
        key=identity('synthetic','boss',event['id'])
        boss_core.ensure_event(self.db,event,100,source['revision'])
        self.db.execute('INSERT INTO game_room_routes_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?)',(key,'boss',event['id'],event['id'],'legacy',0,'room-v1','open','a'*32,packed({'bootstrap':snapshot}),NOW))
        room_db=sqlite3.connect(':memory:');room_db.row_factory=sqlite3.Row;self.addCleanup(room_db.close)
        def tx(callback):
            with room_db:return callback()
        store=BossRoomStore(room_db,tx);store.install();store.initialize('synthetic','boss',event['id'],snapshot,[])
        for page in source['pages']:store.pin(key,page['grade'],page['start'],page['questions'])
        for student in self.students:
            sid=student['id'];generation=f'{number*1000+sid:032x}';profile={'name':'Mầm thử nghiệm','grade':5,'mascot':'sprout','xp':0}
            self.db.execute('INSERT INTO game_room_admissions_v1 VALUES(?,?,?,?,?,?,?)',(key,sid,generation,'active',f'synthetic-boss-join-{number}-{sid}','signature',packed(profile)))
            store.admit(key,{'studentId':sid,'generation':generation},profile,None,event['opens_at']*1000)
        for round_number in range(25 if defeated else 1):
            for student in self.students if defeated else self.students[:1]:
                sid=student['id'];actor={'studentId':sid,'generation':f'{number*1000+sid:032x}'};now=(event['opens_at']+round_number*3)*1000
                question=store.read(key,actor,None,now)['room']['question']
                command=f'synthetic-boss-answer-{sid}-{round_number}'
                store.command(key,actor,command,None,{'action':'answer','questionId':question['id'],'requestKey':command,'answer':'2'},None,now,legacy=True)
        if not defeated:store.advance(key,None,event['closes_at']*1000)
        return store,key,event

    def apply_page(self,store,key,event):
        packet=store.pending(key)[0]
        one=settle(self.db,packet,event['closes_at']*1000)
        self.assertEqual(one,settle(self.db,packet,event['closes_at']*1000+1000))
        store.acknowledge(key,packet['eventId'],packet['signature'],one,now=event['closes_at']*1000)
        return packet,one

    def xp(self):return self.db.execute('SELECT sum(xp) FROM student_companions').fetchone()[0]

    def test_later_event_waits_for_earlier_final_receipt_and_first_day_award_once(self):
        early,ek,ee=self.room(0);late,lk,le=self.room(1);before=self.xp()
        self.apply_page(late,lk,le)
        late_final=late.pending(lk)[0]
        with self.assertRaises(RoomError)as error:settle(self.db,late_final,le['closes_at']*1000)
        self.assertEqual(error.exception.status,503);self.assertEqual(self.xp(),before)
        boss_events._settle_due(self.db,le['closes_at']+1)
        self.assertEqual(self.xp(),before,'Legacy cleanup settled a Room-owned event')
        self.apply_page(early,ek,ee);self.apply_page(early,ek,ee)
        self.assertEqual(self.xp(),before+4)
        self.apply_page(late,lk,le)
        self.assertEqual(self.xp(),before+4)
        self.assertEqual(self.db.execute('SELECT event_id,xp FROM boss_rewards').fetchall()[0][0],ee['id'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_rewards WHERE event_id=?',(le['id'],)).fetchone()[0],0)

    def test_final_xp_error_rolls_back_ledger_route_and_receipt_then_retries_once(self):
        store,key,event=self.room(0);before=self.xp();self.apply_page(store,key,event)
        final=store.pending(key)[0]
        self.db.execute('SAVEPOINT synthetic_boss_before_final')
        self.db.execute("CREATE TEMP TRIGGER synthetic_boss_xp_fault BEFORE UPDATE OF xp ON student_companions BEGIN SELECT RAISE(ABORT,'synthetic-boss-fault'); END")
        with self.assertRaises(sqlite3.IntegrityError):settle(self.db,final,event['closes_at']*1000)
        self.db.execute('ROLLBACK TO synthetic_boss_before_final');self.db.execute('RELEASE synthetic_boss_before_final')
        self.assertEqual(self.xp(),before)
        self.assertEqual(self.db.execute('SELECT settled FROM boss_events WHERE id=?',(event['id'],)).fetchone()[0],0)
        self.assertIsNone(self.db.execute('SELECT 1 FROM game_room_receipts_v1 WHERE event_id=?',(final['eventId'],)).fetchone())
        self.apply_page(store,key,event)
        self.assertEqual(self.xp(),before+4)
        self.assertEqual(store.pending(key),[])

    def test_hundred_real_hits_four_participants_keep_victory_top_final_and_cosmetics(self):
        before=self.xp();store,key,event=self.room(0,defeated=True)
        head=store.pending(key)[0]['payload']['head']
        self.assertEqual((head['status'],head['hp'],head['final_student']),('defeated',0,self.students[-1]['id']))
        self.apply_page(store,key,event);self.apply_page(store,key,event)
        self.assertEqual(self.xp(),before+62)
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_rewards').fetchone()[0],13)
        self.assertEqual(self.db.execute('SELECT count(*) FROM boss_decorations').fetchone()[0],4)
        self.assertEqual(self.db.execute('SELECT sum(correct),sum(submitted) FROM boss_members').fetchone()[:],(100,100))


if __name__=='__main__':unittest.main()
