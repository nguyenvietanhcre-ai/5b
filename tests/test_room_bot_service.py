"""Generated BOT admission/checkpoint/restart/ledger integration only."""
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from backend import platform_api as api,game_claims
from backend.room_service import NativeRoomService
from backend.room_native import NativeRooms
import test_room_settlement as fixtures
from test_room_runtime import NOW


class BotRoomServiceTests(unittest.TestCase):
    setUpClass=classmethod(fixtures.RoomSettlementTests.setUpClass.__func__)
    tearDownClass=classmethod(fixtures.RoomSettlementTests.tearDownClass.__func__)

    def setUp(self):
        self.now=NOW
        self.client=self.clients[0];server=self.client.server
        server.game_claim_clock=lambda:self.now
        server.server_address=('127.0.0.1',19862);server.server_port=19862
        source=lambda:[{'id':'synthetic-bot-q'+str(n),'text':'1 + 1 = ?','answer':'2','difficulty':0,'responseMode':'input'}for n in range(20)]
        server.qa_arena_enabled=True
        server.qa_arena_source=SimpleNamespace(qa_only=True,purpose='arena-duel-QA',metadata=lambda:{'qaOnly':True},questions=lambda *_:source())
        server.qa_arena_bot_source=SimpleNamespace(qa_only=True,purpose='arena-bot-qa',metadata=lambda:{'qaOnly':True,'purpose':'arena-bot-qa'},questions=lambda *_:source())
        self.client.headers.update(Host='127.0.0.1:19862',Origin='http://127.0.0.1:19862')
        with closing(sqlite3.connect(self.path))as db:
            db.execute('CREATE TABLE IF NOT EXISTS group_games_qa_owner(label TEXT NOT NULL)')
            if not db.execute('SELECT 1 FROM group_games_qa_owner').fetchone():db.execute("INSERT INTO group_games_qa_owner VALUES('group-games-qa-new-synthetic-only')")
            db.commit()
        self.room_path=Path(self.directory.name)/'generated-bot-rooms'
        self.service=NativeRoomService(server,self.room_path,'synthetic',new_bots=True,clock=lambda:self.now)
        self.addCleanup(self.service.close)

    def call(self,path,body=None):
        self.client.path='/api/v1/'+path;self.client.headers['X-CSRF-Token']=self.client.csrf
        result=self.service.dispatch(self.client,'GET' if body is None else 'POST',self.client.path.split('?')[0],body)
        if result is None:result=api.dispatch_legacy(self.client,'GET' if body is None else 'POST',self.client.path.split('?')[0],body)
        value,status=result;self.assertEqual(status,200)
        return value

    def test_checkpoint_only_writes_room_restart_extends_lease_and_release_grants_zero_xp(self):
        with closing(sqlite3.connect(self.path))as db:
            before_xp=list(db.execute('SELECT student_id,xp FROM student_companions ORDER BY student_id'))
        started=self.call('bot/start',{'requestKey':'synthetic-bot-create1','scope':'weekly'})
        replay=self.call('bot/start',{'requestKey':'synthetic-bot-create1','scope':'weekly'})
        claim=started['gameClaim'];cid=claim['claimId']
        self.assertEqual(replay['gameClaim']['claimId'],cid)
        self.assertEqual(len(started['questions']),20)
        self.assertEqual(started['xpAward'],0)
        self.assertEqual(started['questionSource']['purpose'],'arena-bot-qa')
        with closing(sqlite3.connect(self.path))as db:
            original=db.execute('SELECT payload_json,expires_at FROM game_claims WHERE claim_id=?',(cid,)).fetchone()
            self.assertNotIn('questions',original[0]);self.assertLess(len(original[0]),5000)
        command={'action':'touch','claimId':cid,'expectedRevision':0,'state':{'index':1,'hp':90,'opponentHp':100,'correct':1,'review':[{'myAnswer':'2','correct':False}]}}
        saved=self.call('game-claim',command)['claim']
        self.assertEqual(saved['checkpointRevision'],1)
        self.assertTrue(saved['botBattle']['review'][0]['correct'])
        self.assertEqual(self.call('game-claim',command)['claim']['checkpointRevision'],1)
        with self.assertRaises(api.APIError)as error:
            self.call('game-claim',{**command,'state':{'index':2}})
        self.assertEqual(error.exception.status,409)
        self.service.manager.close()
        self.service.manager=NativeRooms(self.room_path,'synthetic',settle=self.service._settle,clock=lambda:self.now)
        restored=self.call('game-claim')['claim']
        self.assertEqual(restored['botBattle']['hp'],90)
        self.now=original[1]-1000
        self.call('game-claim',{'action':'touch','claimId':cid})
        self.now=original[1]+1000
        current=self.call('game-claim?view=summary')['claim']
        self.assertIsNotNone(current);self.assertGreater(current['expiresAt'],self.now)
        self.assertNotIn('botBattle',current)
        with api.connect(self.path)as db:
            self.assertEqual(tuple(db.execute('SELECT payload_json,expires_at FROM game_claims WHERE claim_id=?',(cid,)).fetchone()),original)
            _,banner=game_claims.peek_summary(self.client,db,{'student_id':self._sid(db),'account_id':self._account(db)})
            self.assertIsNotNone(banner)
        released=self.call('game-claim',{'action':'release','claimId':cid,'reason':'finish'})
        self.assertIsNone(released['claim'])
        with closing(sqlite3.connect(self.path))as db:
            self.assertEqual(list(db.execute('SELECT student_id,xp FROM student_companions ORDER BY student_id')),before_xp)
            self.assertEqual(db.execute('SELECT count(*) FROM game_room_receipts_v1').fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM daily_usage WHERE category='bot'").fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM duels').fetchone()[0],0)

    @staticmethod
    def _sid(db):return db.execute('SELECT id FROM students ORDER BY id LIMIT 1').fetchone()[0]
    @staticmethod
    def _account(db):return db.execute('SELECT account_id FROM students ORDER BY id LIMIT 1').fetchone()[0]


if __name__=='__main__':unittest.main()
