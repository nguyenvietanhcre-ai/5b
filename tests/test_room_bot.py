"""Room-local unranked BOT state/replay/deadlines on synthetic questions."""
import unittest
from backend.room_engine import RoomEngine
from backend.room_protocol import RoomError
from test_room_runtime import store,NOW,RID,ACTOR


def snapshot():
    bank=[{'id':'synthetic-bot-'+str(n),'text':'x'*10000,'answer':'2','difficulty':0,'responseMode':'input'}for n in range(20)]
    return {'game':'duel','members':{'1':{'accountId':11}},'room':{
          'id':RID,'code':'ABC12345','grade':5,'scope':'weekly','created':NOW/1000,'public':False,
          'status':'playing','playMode':'bot','sourcePool':'synthetic','questions':bank,'expiresAt':(NOW+60000)/1000,
          'bot':{'initial':{'grade':5,'index':0,'hp':100,'opponentHp':100,'correct':0,'review':[]},
                 'state':{},'checkpointRevision':0,'idleGraceMs':60000,'hardExpiresAt':NOW+3600000}}}


class BotRoomTests(unittest.TestCase):
    def setUp(self):
        self.store=store();self.addCleanup(self.store.db.close)
        self.key='qa:duel:'+RID;self.engine=RoomEngine()
        self.store.initialize('qa','duel',RID,snapshot(),[ACTOR])

    def test_replay_preserves_exact_response_without_repeating_question_bank_in_receipts(self):
        first=None
        for n in range(10):
            body={'action':'touch','expectedRevision':n,'state':{'index':n,'hp':100-n,'correct':n,'review':[{'myAnswer':'2'}]*(n+1)}}
            result=self.store.command(self.key,ACTOR,'synthetic-checkpoint-'+str(n),n,body,self.engine.command,NOW+1000*n)
            self.assertEqual(result,self.store.command(self.key,ACTOR,'synthetic-checkpoint-'+str(n),n,body,self.engine.command,NOW+1000*n+1))
            if n==0:first=(body,result)
        # A late retry must return its original state, not the newest snapshot.
        self.assertEqual(first[1],self.store.command(self.key,ACTOR,'synthetic-checkpoint-0',0,first[0],self.engine.command,NOW+11000))
        stored=list(self.store.db.execute("SELECT length(response) FROM room_commands_v1 WHERE actor!='system'"))
        self.assertTrue(all(row[0]<5000 for row in stored))
        self.assertEqual(len(self.store.db.execute('SELECT payload FROM room_questions_v1').fetchone()[0])>200000,True)
        self.assertLess(len(self.store.db.execute('SELECT payload FROM room_state_v1').fetchone()[0]),5000)

    def test_heartbeat_extends_idle_deadline_without_changing_checkpoint_revision(self):
        result=self.store.command(self.key,ACTOR,'synthetic-heartbeat',0,{'action':'touch'},self.engine.command,NOW+50000)
        self.assertEqual(result['room']['checkpointRevision'],0)
        self.assertEqual(self.engine.due(self.store._load(self.key)[1]),NOW+110000)

    def test_expired_room_cannot_be_revived_and_queues_one_zero_xp_settlement(self):
        result=self.store.command(self.key,ACTOR,'synthetic-too-late',0,{'action':'touch'},self.engine.command,NOW+60000)
        self.assertEqual(result['room']['status'],'expired')
        event=self.store.pending(self.key)[0]
        self.assertEqual(event['payload']['snapshot']['room']['playMode'],'bot')
        self.store.advance(self.key,self.engine.advance,NOW+120000)
        self.assertEqual(self.store.pending(self.key)[0],event)


if __name__=='__main__':unittest.main()
