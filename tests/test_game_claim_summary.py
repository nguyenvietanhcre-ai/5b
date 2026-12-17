import unittest,json
from contextlib import contextmanager
from unittest.mock import patch
import test_family_child_limit as fixtures
from backend import platform_api as api,family_accounts as family,game_claims as claims


class GameClaimSummaryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.FamilyChildLimitTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.add(1)
        with api.connect(self.f.path)as db:self.sid=family._children(db,family._row(self.f.client,db))[0]['student_id']
        self.f.client.call('select',{'childId':self.sid});self.f.client.call('state')
        self.handler=self.f.client;self.handler.path='/api/v1/game-claim?view=summary'
    @contextmanager
    def observe(self):
        original=api.connect;sql=[];writers=[]
        @contextmanager
        def traced(path,write=False):
            writers.append(write)
            with original(path,write)as db:
                db.set_trace_callback(sql.append)
                try:yield db
                finally:db.set_trace_callback(None)
        with patch.object(api,'connect',traced):yield sql,writers
    def test_idle_banner_never_reconciles_or_opens_writer(self):
        with self.observe()as(sql,writers),patch.object(claims,'current',side_effect=AssertionError('Unrelated reconciliation')):
            result=claims.dispatch(self.handler,'GET','/api/v1/game-claim',{})
        self.assertEqual(result,({'claim':None},200));self.assertNotIn(True,writers)
        self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','BEGIN IMMEDIATE'))for s in sql))
    def test_summary_keeps_resume_fields_without_loading_bot_questions(self):
        with api.connect(self.f.path,True)as db:
            session=api.read_session(self.handler,db)
            claims.bind(self.handler,db,session,'duel','bot','qa-room',claims.pool(self.handler,db),{'resumeUrl':'/tran-dau/','initial':{'grade':5,'questions':[{'problem':'PRIVATE-QUESTION'}]}},claims.now(self.handler)+60000)
        with self.observe()as(sql,writers):result,status=claims.dispatch(self.handler,'GET','/api/v1/game-claim',{})
        self.assertEqual(status,200);self.assertEqual(result['claim']['roomId'],'qa-room');self.assertNotIn('botBattle',result['claim'])
        self.assertNotIn('PRIVATE-QUESTION',json.dumps(result));self.assertNotIn(True,writers)
        selected=[s for s in sql if 'FROM game_claims'in s]
        self.assertEqual(len(selected),1);self.assertIn('json_object',selected[0]);self.assertNotIn('SELECT *',selected[0])
    def test_legacy_room_is_returned_to_authoritative_reconciliation(self):
        with patch.object(claims,'peek_summary',return_value=(True,None)):
            self.assertIsNone(claims.read_summary(self.handler))
