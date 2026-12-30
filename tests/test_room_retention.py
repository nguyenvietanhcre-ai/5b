"""Generated in-memory rooms; Main history is never a retention target."""
import json
import unittest
from test_room_runtime import store,duel,ACTOR,OTHER,NOW,RID
from backend.room_engine import RoomEngine
from backend.room_protocol import identity,RoomError
from backend.room_store import RETENTION_MS
from backend.room_listing import listing


class RoomRetentionTests(unittest.TestCase):
    def setUp(self):
        self.store=store();self.addCleanup(self.store.db.close)
        self.key=identity('qa','duel',RID);self.engine=RoomEngine()
        self.store.initialize('qa','duel',RID,duel(),[ACTOR,OTHER])

    def finish(self):
        self.store.command(self.key,ACTOR,'synthetic-retention-command',0,{'action':'leave'},self.engine.command,NOW+4000)
        return self.store.pending(self.key)[0]

    def ack(self,event,now=NOW):
        self.store.acknowledge(self.key,event['eventId'],event['signature'],
                               {'accepted':True,'eventId':event['eventId'],'historyReady':True,'results':{}},now=now)

    def test_never_prunes_active_or_pending_rooms(self):
        self.assertIsNone(self.store.retain(self.key,NOW+RETENTION_MS*2))
        event=self.finish()
        self.assertIsNone(self.store.retain(self.key,NOW+RETENTION_MS*2))
        self.assertEqual(self.store.pending(self.key)[0],event)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM room_questions_v1').fetchone()[0],1)

    def test_retention_requires_fixed_ack_age_and_terminal_directory_ack(self):
        event=self.finish();self.ack(event)
        self.ack(event,NOW+RETENTION_MS-1)
        self.assertEqual(self.store.retain(self.key,NOW+1),NOW+RETENTION_MS)
        self.assertEqual(self.store.retain(self.key,NOW+RETENTION_MS),NOW+RETENTION_MS+300000)
        rev,state=self.store._load(self.key)
        self.store.directory_ack(listing(self.key,rev,state))
        self.assertIsNone(self.store.retain(self.key,NOW+RETENTION_MS))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM room_questions_v1').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM room_commands_v1').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT payload FROM room_outbox_v1').fetchone()[0],'{}')
        self.assertLess(len(self.store.db.execute('SELECT payload FROM room_state_v1').fetchone()[0]),2000)
        self.assertEqual(self.store.pending(self.key),[])
        self.store.advance(self.key,self.engine.advance,NOW+RETENTION_MS+1)
        with self.assertRaises(RoomError) as error:self.store.read(self.key,ACTOR,self.engine.view,NOW)
        self.assertEqual(error.exception.status,410)
        self.assertIsNone(self.store.retain(self.key,NOW+RETENTION_MS*2))

    def test_invalid_receipt_cannot_start_retention_or_remove_outbox(self):
        event=self.finish()
        for receipt in ({'accepted':False,'eventId':event['eventId']},{'accepted':True,'eventId':'other'}):
            with self.assertRaises(RoomError):self.store.acknowledge(self.key,event['eventId'],event['signature'],receipt,now=NOW)
        self.assertEqual(len(self.store.pending(self.key)),1)


if __name__=='__main__':unittest.main()
