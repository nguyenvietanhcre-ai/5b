"""Actual native account/room orchestration with generated accounts and decks."""
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import test_room_settlement as fixtures
from test_room_runtime import NOW
from test_room_boss import EVENT
from test_boss_shared_decks import questions
from backend import platform_api as api,boss_events
from backend.room_service import NativeRoomService


class BossRoomServiceTests(unittest.TestCase):
    setUpClass=classmethod(fixtures.RoomSettlementTests.setUpClass.__func__)
    tearDownClass=classmethod(fixtures.RoomSettlementTests.tearDownClass.__func__)

    def test_native_join_hit_leave_rejoin_final_history_and_no_live_progress_in_main(self):
        clock=[NOW];host,guest=self.clients;server=host.server
        server.server_address=('127.0.0.1',19862);server.server_port=19862
        server.game_claim_clock=lambda:clock[0]
        for client in self.clients:client.headers.update(Host='127.0.0.1:19862',Origin='http://127.0.0.1:19862')
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO staff_users(id,login,full_name,password_hash,role,status,created_at)VALUES(1,'synthetic-boss-admin','QA','x','admin','active','2026-01-01')")
            from backend.boss_bank import activate
            activate(db,db.execute('SELECT *FROM staff_users WHERE id=1').fetchone(),{'revision':'synthetic-boss-v1','questions':questions()})
        service=NativeRoomService(server,Path(self.directory.name)/'generated-boss-rooms','synthetic',new_boss=True,clock=lambda:clock[0])
        self.addCleanup(service.close)
        def call(client,path,body=None):
            client.path='/api/v1/'+path;client.headers['X-CSRF-Token']=client.csrf
            result,status=service.dispatch(client,'GET'if body is None else'POST',client.path,body)
            self.assertEqual(status,200);return result
        following={**EVENT,'id':'2027-01-01-toi','opens_at':EVENT['closes_at']+10000,'closes_at':EVENT['closes_at']+11800}
        with patch.object(boss_events,'_window',return_value=(EVENT,following)):
            first=call(host,'boss/join',{'requestKey':'synthetic-boss-join-001'})
            guest_join=call(guest,'boss/join',{'requestKey':'synthetic-boss-join-002'})
            self.assertEqual(first['event']['question'],guest_join['event']['question'])
            self.assertNotIn('answer',first['event']['question'])
            self.assertEqual(first['gameClaim']['roomRuntime'],'room-v1')
            self.assertEqual(first['event']['hp'],100)
            with api.connect(self.path)as db:
                self.assertEqual(db.execute('SELECT count(*)FROM boss_members').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*)FROM boss_answers').fetchone()[0],0)
                self.assertTrue(all(row[0]=='[]'for row in db.execute('SELECT payload_json FROM boss_decks')))
                before=db.execute('SELECT sum(xp)FROM student_companions').fetchone()[0]
            body={'eventId':EVENT['id'],'claimId':first['gameClaim']['claimId'],'requestKey':'synthetic-boss-answer-001','questionId':first['event']['question']['id'],'answer':'2'}
            hit=call(host,'boss/answer',body);replay=call(host,'boss/answer',body)
            self.assertEqual(hit['event']['hp'],99);self.assertEqual(replay['event']['hp'],99)
            state=call(host,'boss/state');self.assertEqual(state['event']['submitted'],1)
            self.assertEqual(state['event']['questionStartsAt'],NOW+3000)
            call(host,'game-claim',{'action':'leave','claimId':first['gameClaim']['claimId']})
            observer=call(host,'boss/state');self.assertFalse(observer['event']['joined']);self.assertIsNone(observer['event']['question'])
            with patch.object(api,'grade_for_student',return_value=4):
                with self.assertRaises(api.APIError)as error:call(host,'boss/join',{'requestKey':'synthetic-boss-rejected-grade'})
            self.assertEqual(error.exception.status,409)
            with api.connect(self.path)as db:
                old=db.execute('SELECT generation FROM game_room_admissions_v1 WHERE generation=?',(first['gameClaim']['claimId'],)).fetchone()
                self.assertIsNotNone(old,'Rejected rejoin erased accepted Boss progress ownership')
            again=call(host,'boss/join',{'requestKey':'synthetic-boss-join-003'})
            self.assertNotEqual(again['gameClaim']['claimId'],first['gameClaim']['claimId'])
            self.assertEqual(again['event']['submitted'],1)
            with api.connect(self.path)as db:
                self.assertEqual(db.execute('SELECT count(*)FROM boss_members').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT sum(xp)FROM student_companions').fetchone()[0],before)
                self.assertFalse(__import__('backend.background_workers',fromlist=['boss_hint']).boss_hint(db,EVENT['closes_at']+1))
            clock[0]=EVENT['closes_at']*1000
            key='synthetic:boss:'+EVENT['id']
            for _ in range(4):service.manager.advance(key)
            final=call(host,'boss/state')
            self.assertEqual(final['event']['status'],'expired');self.assertEqual(final['event']['rewardXp'],4)
            self.assertIsNone(final['gameClaim'])
            with api.connect(self.path)as db:
                self.assertEqual(db.execute('SELECT count(*)FROM boss_members').fetchone()[0],2)
                self.assertEqual(db.execute('SELECT count(*)FROM boss_answers').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT sum(xp)FROM student_companions').fetchone()[0],before+4)
                self.assertEqual(db.execute("SELECT count(*)FROM game_room_receipts_v1 WHERE event_id LIKE '%:boss:1:%'").fetchone()[0],2)
                self.assertEqual(db.execute('SELECT count(*)FROM game_room_control_outbox_v1 WHERE acknowledged=0').fetchone()[0],0)
            service.manager.advance(key)
            self.assertEqual(call(host,'boss/state')['event']['rewardXp'],4)


if __name__=='__main__':unittest.main()
