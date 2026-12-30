"""Generated-only group API lifecycle, including removed/re-admitted guests."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
import test_room_settlement as fixtures
from backend.room_service import NativeRoomService
from backend.group_games import QuestionSource
from backend.group_game_bots import BotGroupGames
from backend.room_protocol import RoomError
from backend.platform_api import APIError
from test_room_runtime import NOW


class GroupRoomServiceTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RoomSettlementTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.RoomSettlementTests.tearDownClass.__func__)

    def setUp(self):
        self.now = NOW
        self.host, self.guest = self.clients
        source = QuestionSource([{'id':'synthetic-group-'+str(n),'revision':1,'text':'1 + 1 = ?',
                    'answer':'2','answerKind':'number','responseMode':'typed','grade':5,
                    'purpose':'group-games'} for n in range(20)],qa_only=True,revision='synthetic-group-v1')
        server = self.host.server
        server.group_games = BotGroupGames(source,policy_approved=True,qa_only=True,clock=lambda:self.now)
        server.game_claim_clock = lambda:self.now
        for client in self.clients:
            client.headers.update(Host='localhost:19863',Origin='http://localhost:19863')
        self.service = NativeRoomService(server,Path(self.directory.name)/'generated-rooms',
                            'synthetic',new_groups=True,clock=lambda:self.now)
        self.addCleanup(self.service.close)

    def call(self, client, path, body=None):
        client.path='/api/v1/group-games/'+path
        client.headers['X-CSRF-Token']=client.csrf
        result,status=self.service.dispatch(client,'GET' if body is None else 'POST',client.path,body)
        self.assertEqual(status,200)
        return result

    def test_waiting_leave_rejoin_generation_start_forfeit_and_expiry(self):
        first=self.call(self.host,'rooms',{'mode':'capture_flag','public':True,'requestKey':'synthetic-group-create'})
        room=first['room'];rid=room['id'];key='synthetic:capture_flag:'+rid
        listed=self.call(self.guest,'rooms')['rooms']
        self.assertIn(rid,[r['id'] for r in listed])
        joined=self.call(self.guest,'join',{'code':room['code'],'requestKey':'synthetic-group-join1'})
        old_actor={'studentId':joined['room']['meStudentId'],'generation':joined['gameClaim']['claimId']}
        left=self.call(self.guest,'rooms/'+rid+'/leave',{'requestKey':'synthetic-group-leave1','claimId':old_actor['generation']})
        self.assertIsNone(left['gameClaim'])
        duplicate=self.call(self.guest,'rooms/'+rid+'/leave',{'requestKey':'synthetic-group-leave1','claimId':old_actor['generation']})
        self.assertEqual(duplicate['room'],left['room'])
        with self.assertRaises(APIError) as error:
            self.call(self.guest,'rooms/'+rid)
        self.assertEqual(error.exception.status,403)
        rejoined=self.call(self.guest,'join',{'code':room['code'],'requestKey':'synthetic-group-join2'})
        self.assertNotEqual(rejoined['gameClaim']['claimId'],old_actor['generation'])
        with self.assertRaises(RoomError):
            self.service.manager.call('read_room',{'tenant':'synthetic','game':'capture_flag','roomId':rid,'actor':old_actor})
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM group_game_rooms WHERE id=?',(rid,)).fetchone()[0],0,'Active room leaked into SchoolBackend')
        self.now += 30000
        self.service.manager.advance(key)
        waiting=self.call(self.host,'rooms/'+rid)['room']
        self.assertTrue(waiting['hostDecision'])
        self.assertEqual(len(waiting['players']),5)
        started=self.call(self.host,'rooms/'+rid+'/start',{'requestKey':'synthetic-group-start1','composition':','.join(str(p['studentId']) for p in waiting['players'])})
        self.assertEqual(started['room']['status'],'playing')
        self.assertNotIn('answer',started['room']['question'])
        self.call(self.guest,'rooms/'+rid+'/leave',{'requestKey':'synthetic-group-leave2','claimId':rejoined['gameClaim']['claimId']})
        self.assertIsNone(self.call(self.guest,'rooms/'+rid)['gameClaim'])
        self.call(self.host,'rooms/'+rid+'/leave',{'requestKey':'synthetic-group-hostleave'})
        self.now += 2000000
        self.service.manager.advance(key)
        final=self.call(self.host,'rooms/'+rid)
        self.assertEqual(final['room']['status'],'finished')
        self.assertFalse(final['room']['settlementPending'])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM group_game_rooms WHERE id=?',(rid,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM game_claims').fetchone()[0],0)
        self.assertEqual(self.service.process_controls(),0)

    def test_bot_room_cancellation_never_awards_xp_or_accepts_another_human(self):
        with closing(sqlite3.connect(self.path)) as db:
            before=list(db.execute('SELECT student_id,xp FROM student_companions ORDER BY student_id'))
        first=self.call(self.host,'rooms',{'mode':'capture_flag','playMode':'bot','requestKey':'synthetic-bot-group-create'})
        self.assertEqual(first['room']['status'],'playing')
        self.assertFalse(first['room']['ranked'])
        with self.assertRaises(APIError):
            self.call(self.guest,'join',{'code':first['room']['code'],'requestKey':'synthetic-bot-group-join'})
        left=self.call(self.host,'rooms/'+first['room']['id']+'/leave',{'requestKey':'synthetic-bot-group-leave'})
        self.assertEqual(left['room']['status'],'finished')
        self.assertTrue(all(r['points']==0 for r in left['room']['rankings']))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(list(db.execute('SELECT student_id,xp FROM student_companions ORDER BY student_id')),before)


if __name__=='__main__':unittest.main()
