"""Semantic/parity checks with generated BOT state; no database required."""
import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from backend.bot_checkpoint import checkpoint_payload
from backend import game_claims
from backend.api_errors import APIError
from test_room_runtime import NOW


def initial():
    return {'initial':{'grade':5,'questions':[{'text':'1+1=?','answer':'2','responseMode':'input'}for _ in range(20)]},
            'state':{},'checkpointRevision':0,'idleGraceMs':120000,'hardExpiresAt':NOW+3600000}


class BotCheckpointTests(unittest.TestCase):
    def test_valid_snapshot_matches_existing_checkpoint_without_mutating_input(self):
        for state in ({'index':0,'hp':100,'opponentHp':100,'correct':0},
                      {'index':1,'hp':90,'opponentHp':80,'correct':1,'review':[{'myAnswer':'2','correct':False}]},
                      {'index':0,'resolved':True,'damage':10,'lastAttack':{'attacker':'me','defended':False,'damage':10}}):
            original=initial();body={'expectedRevision':0,'state':state};captured=[]
            class Writer:
                def execute(self,sql,values):captured.append(values)
            handler=SimpleNamespace(server=SimpleNamespace(game_claim_clock=lambda:NOW))
            game_claims.checkpoint(handler,Writer(),{'student_id':1},body,{'payload_json':json.dumps(original),'claim_id':'1'*32})
            actual,expires=checkpoint_payload(original,body,NOW)
            self.assertEqual(actual,json.loads(captured[0][0]))
            self.assertEqual(expires,captured[0][2])
            self.assertEqual(original,initial())

    def test_replay_revision_and_backward_progress_are_rejected(self):
        saved,_=checkpoint_payload(initial(),{'expectedRevision':0,'state':{'index':1,'hp':90,'opponentHp':80,'correct':1,'resolved':True}},NOW)
        for revision,state in ((0,{'index':2}),(1,{'index':0}),(1,{'hp':100}),(1,{'correct':0}),(1,{'resolved':False})):
            with self.assertRaises(APIError)as error:checkpoint_payload(saved,{'expectedRevision':revision,'state':state},NOW)
            self.assertEqual(error.exception.status,409)

    def test_invalid_types_and_unbounded_browser_fields_are_rejected(self):
        for state in ({'deadline':float('nan')},{'hp':True},{'index':21},{'damage':21},
                      {'lastAttack':{'attacker':'someone-else'}},{'review':[{'myAnswer':'x'*501}]},
                      {'draftAnswer':'x'*501},{'resolved':'yes'}):
            with self.assertRaises(APIError):checkpoint_payload(initial(),{'expectedRevision':0,'state':state},NOW)


if __name__=='__main__':unittest.main()
