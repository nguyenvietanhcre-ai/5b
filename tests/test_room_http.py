"""Real native HTTP transport on a dedicated loopback port; generated DB only."""
import json
import sqlite3
import threading
import time
import unittest
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request,build_opener,ProxyHandler
import test_room_settlement as fixtures
from backend import server as native
from backend.room_service import NativeRoomService


class RoomHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.RoomSettlementTests.setUpClass.__func__(cls)
        cls.http=ThreadingHTTPServer(('127.0.0.1',19864),native.Handler)
        native.configure_runtime(cls.http,SimpleNamespace(database=cls.path,port=19864))
        cls.http.review_upgrades=True
        cls.http.qa_arena_enabled=True
        cls.http.qa_arena_source=SimpleNamespace(qa_only=True,purpose='arena-duel-QA',metadata=lambda:{'qaOnly':True},
                 questions=lambda *_:[{'id':'synthetic-http-q'+str(n),'text':'1 + 1 = ?',
                                      'answer':'2','difficulty':0,'responseMode':'input'}for n in range(20)])
        with closing(sqlite3.connect(cls.path))as db:
            db.execute('CREATE TABLE group_games_qa_owner(label TEXT NOT NULL)')
            db.execute("INSERT INTO group_games_qa_owner VALUES('group-games-qa-new-synthetic-only')")
            db.commit()
        cls.http.room_service=NativeRoomService(cls.http,Path(cls.directory.name)/'generated-rooms',new_duels=True,start=True)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.thread.start()
        cls.opener=build_opener(ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.thread.join(timeout=5)
        cls.http.room_service.close()
        hub=getattr(cls.http,'game_live_hub',None)
        if hub:hub.stop.set();hub.worker.join(timeout=2)
        cls.http.server_close();cls.http.game_reads.close();cls.http.game_writes.close()
        fixtures.RoomSettlementTests.tearDownClass.__func__(cls)

    def request(self,client,path,body=None,status=200):
        headers={'Origin':'http://127.0.0.1:19864','Content-Type':'application/json',
                 'Cookie':client.headers['Cookie'],'X-CSRF-Token':client.csrf}
        request=Request('http://127.0.0.1:19864'+path,None if body is None else json.dumps(body).encode(),headers)
        try:response=self.opener.open(request,timeout=15)
        except HTTPError as error:response=error
        with response:
            raw=response.read();self.assertEqual(response.status,status,raw[:300])
        return json.loads(raw)

    def test_http_quick_join_claim_banner_and_leave_preserve_one_authoritative_result(self):
        host,guest=self.clients
        first=self.request(host,'/api/v1/arena',{'action':'quick','requestKey':'synthetic-native-http-quick1'})
        second=self.request(guest,'/api/v1/arena',{'action':'quick','requestKey':'synthetic-native-http-quick2'})
        self.assertEqual(first['code'],second['code'])
        replay=self.request(guest,'/api/v1/arena',{'action':'quick','requestKey':'synthetic-native-http-quick2'})
        self.assertEqual((replay['code'],replay['token']),(second['code'],second['token']))
        self.assertEqual(len(self.http.arena.rooms),0)
        claim=self.request(host,'/api/v1/game-claim?view=summary')['claim']
        self.assertEqual(claim['roomRuntime'],'room-v1')
        self.assertIn(claim['roomStatus'],('preparing','playing'))
        self.request(host,'/api/v1/arena',{'action':'state','code':first['code'],'token':second['token']},403)
        time.sleep(3.1)
        closed=self.request(guest,'/api/v1/game-claim',{'action':'leave','claimId':second['gameClaim']['claimId']})
        self.assertTrue(closed['left']);self.assertIsNone(closed['claim'])
        result=self.request(host,'/api/v1/arena',{'action':'state','code':first['code'],'token':first['token']})
        self.assertEqual(result['status'],'finished')
        self.assertFalse(result['settlementPending'])
        self.assertIsNone(result['gameClaim'])
        with closing(sqlite3.connect(self.path))as db:
            self.assertEqual(db.execute('SELECT count(*) FROM game_room_receipts_v1').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM game_claims').fetchone()[0],0)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])


if __name__=='__main__':unittest.main()
