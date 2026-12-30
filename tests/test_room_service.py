"""Full native API adapter pipeline; generated DB/accounts/questions only."""
import json
import sqlite3
import unittest
from types import SimpleNamespace
from pathlib import Path
from contextlib import closing
import test_room_settlement as fixtures
from backend.room_service import NativeRoomService
from backend.platform_api import APIError
from test_room_runtime import NOW


class NativeRoomServiceTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RoomSettlementTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.RoomSettlementTests.tearDownClass.__func__)

    def test_create_join_accept_answer_forfeit_history_and_recovery(self):
        clock = [NOW]
        host, guest = self.clients
        server = host.server
        server.server_address = ('127.0.0.1',19862)
        server.server_port = 19862
        for client in self.clients:
            client.headers.update(Host='127.0.0.1:19862',Origin='http://127.0.0.1:19862')
        server.game_claim_clock = lambda: clock[0]
        source = SimpleNamespace(qa_only=True, purpose='arena-duel-QA',
                 questions=lambda *_: [{'id':'synthetic-'+str(n),'text':str(n+1)+' + 1 = ?',
                     'answer':str(n+2),'difficulty':0,'responseMode':'input'} for n in range(20)])
        server.qa_arena_enabled = True
        server.qa_arena_source = source
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE group_games_qa_owner(label TEXT NOT NULL)')
            db.execute("INSERT INTO group_games_qa_owner VALUES('group-games-qa-new-synthetic-only')")
            db.commit()
        service = NativeRoomService(server, Path(self.directory.name)/'generated-rooms',
                                    'synthetic', new_duels=True, clock=lambda:clock[0])
        self.addCleanup(service.close)
        def call(client, body):
            client.path='/api/v1/arena'
            client.headers['X-CSRF-Token']=client.csrf
            result,status=service.dispatch(client,'POST','/api/v1/arena',body)
            self.assertEqual(status,200)
            return result
        first=call(host,{'action':'create','requestKey':'synthetic-create1'})
        with self.assertRaises(APIError)as error:call(host,[])
        self.assertEqual(error.exception.status,400)
        self.assertEqual(first['gameClaim']['roomRuntime'],'room-v1')
        self.assertNotIn('answer',json.dumps(first))
        second=call(guest,{'action':'join','code':first['code'],'requestKey':'synthetic-join1'})
        self.assertNotEqual(first['token'],second['token'])
        state=call(host,{'action':'state','code':first['code'],'token':first['token']})
        self.assertEqual(state['status'],'challenged')
        with self.assertRaises(APIError) as error:
            call(guest,{'action':'accept','code':second['code'],'token':second['token']})
        self.assertEqual(error.exception.status,403)
        accepted=call(host,{'action':'accept','code':first['code'],'token':first['token']})
        self.assertEqual(accepted['status'],'preparing')
        clock[0]+=3000
        key='synthetic:duel:'+first['roomRoute']['roomId']
        service.manager.advance(key)
        playing=call(host,{'action':'state','code':first['code'],'token':first['token']})
        self.assertEqual(playing['status'],'playing')
        self.assertNotIn('answer',playing['battle']['questions'][0])
        remote_calls=[]
        original_remote=service.requests.remote
        async def measured_remote(method,value):
            remote_calls.append(method)
            return await original_remote(method,value)
        service.requests.remote=measured_remote
        answered=call(host,{'action':'answer','code':first['code'],'token':first['token'],'index':0,'answer':'2'})
        self.assertEqual(answered['battle']['correct'],1)
        self.assertEqual(remote_calls,['compat_command_room'],'Answer must not need a second service hop for its current view')
        remote_calls.clear()
        duplicate=call(host,{'action':'answer','code':first['code'],'token':first['token'],'index':0,'answer':'2'})
        self.assertEqual(duplicate['battle']['correct'],1)
        self.assertEqual(remote_calls,['compat_command_room'])
        left=call(guest,{'action':'leave','code':second['code'],'token':second['token'],'claimId':second['gameClaim']['claimId']})
        self.assertEqual(left['status'],'finished')
        self.assertFalse(left['settlementPending'])
        self.assertIsNone(left['gameClaim'])
        result=call(host,{'action':'state','code':first['code'],'token':first['token']})
        self.assertEqual(result['result']['reason'],'forfeit')
        self.assertEqual(result['result']['points'],0)
        self.assertIsNone(result['gameClaim'])
        from backend.room_store import RETENTION_MS
        with service.manager._open(key)as isolated:
            isolated.retain(key,clock[0]+RETENTION_MS+1)
            self.assertTrue(isolated._load(key)[1].get('_compacted'))
        after_compaction=call(host,{'action':'state','code':first['code'],'token':first['token']})
        self.assertEqual(after_compaction['result'],result['result'],'Owned history changed after Room compaction')
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM game_claims').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM game_room_receipts_v1').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM game_room_control_outbox_v1 WHERE acknowledged=0').fetchone()[0],0)
        self.assertEqual(service.process_controls(),0)
        self.assertEqual(len(server.arena.rooms),0,'Native legacy Arena RAM still owns the new room')


if __name__ == '__main__':
    unittest.main()
