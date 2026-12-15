from contextlib import closing
import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import ai_feedback as ai, ai_provider as provider, ai_runtime as runtime
from backend.platform_api import APIError

def reply(value,status='completed'):
    return {'status':status,'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(value)}]}], 'usage':{'input_tokens':100,'output_tokens':50}}

class RealAI(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'ai.sqlite3'
        self.db=sqlite3.connect(self.path);self.db.row_factory=sqlite3.Row
        self.db.executescript(ai.SCHEMA+runtime.SCHEMA)
        self.problem=ai.PROBLEMS['g3-perimeter']
    def tearDown(self):self.db.close();self.temp.cleanup()
    def attempt(self,index=1):
        a=ai.create(self.db,1,3,{'problemKey':self.problem['key'],'mode':'typed','text':self.problem['sample'],'requestKey':f'test-real-{index}'})
        return ai.owned(self.db,1,a['id'])
    def grade_value(self):
        return {'summary':'Em đã tính đủ bốn cạnh.','criteria':[{'status':'correct','comment':'Phép tính và đơn vị phù hợp.','evidence':[{'line':2,'quote':self.problem['sample'].splitlines()[1]}]}]}
    def test_responses_payload_does_not_store_or_send_identity(self):
        captured=[]
        result=provider.grade(self.problem,self.problem['sample'],lambda p:(captured.append(p) or reply(self.grade_value())))
        self.assertEqual(result['score'],10);self.assertEqual(result['provider'],'openai')
        payload=captured[0];self.assertFalse(payload['store']);self.assertNotIn('tools',payload)
        self.assertTrue(payload['text']['format']['strict']);self.assertNotIn('student_id',json.dumps(payload))
        self.assertEqual(result['usage']['estimatedCost'],.0007)
    def test_grade_rejects_fabricated_evidence_and_counts(self):
        for mutate in (lambda v:v['criteria'][0]['evidence'][0].update(quote='invented'),lambda v:v['criteria'].clear(),lambda v:v['criteria'][0].update(status='anything')):
            value=self.grade_value();mutate(value)
            with self.assertRaises(provider.ProviderError):provider.grade(self.problem,self.problem['sample'],lambda p:reply(value))
    def test_no_evidence_means_ungraded(self):
        value=self.grade_value();value['criteria'][0]['evidence']=[]
        result=provider.grade(self.problem,self.problem['sample'],lambda p:reply(value))
        self.assertIsNone(result['score']);self.assertEqual(result['status'],'needs_review')
    def test_refusal_incomplete_malformed_and_missing_usage(self):
        values=[reply({},'incomplete'),{'status':'completed','output':[{'type':'message','content':[{'type':'refusal'}]}]}, {'status':'completed','output':[]},reply(self.grade_value())]
        values[-1].pop('usage')
        for value in values:
            with self.assertRaises(provider.ProviderError):provider.grade(self.problem,self.problem['sample'],lambda p:value)
    def test_ocr_payload_and_uncertainty(self):
        calls=[];result=provider.transcribe(b'image','image/png',lambda p:(calls.append(p) or reply({'text':'12 + 8 = 20','uncertain':True})))
        self.assertTrue(result['uncertain']);self.assertEqual(calls[0]['input'][0]['content'][0]['detail'],'high')
        with self.assertRaises(provider.ProviderError):provider.transcribe(b'image','image/png',lambda p:reply({'text':'','uncertain':False}))
    def test_synthetic_gate_rejects_arbitrary_text_images(self):
        for body in ({'mode':'typed','text':'Nguyen Van A, số điện thoại...'}, {'mode':'image','sampleImage':True,'image':{}}, {'mode':'image','image':{}}):
            with self.assertRaises(APIError):runtime.validate_create(body,self.problem)
        for text in runtime.variants(self.problem):self.assertEqual(runtime.validate_create({'mode':'typed','text':text},self.problem)['text'],text)
    def test_server_fixture_images_exist_for_all_grades(self):
        for problem in ai.PROBLEMS.values():
            raw=runtime.fixture_image(problem);self.assertTrue(raw.startswith(b'\x89PNG'));self.assertLess(len(raw),ai.MAX_IMAGE)
    def test_invalid_submission_types_are_rejected(self):
        for value in (None,42,[],{}):
            with self.assertRaises(APIError):runtime.validate_create({'mode':'typed','text':value},self.problem)
        for value in (None,42,[]):
            with self.assertRaises(APIError):ai.validate_text(value)
    def test_config_requires_explicit_provider_and_key(self):
        with patch.dict(os.environ,{'MAM_TOAN_AI_PROVIDER':'mock','OPENAI_API_KEY':'not-a-real-key'}):self.assertFalse(provider.ready())
    def test_confirmed_env_file_is_loaded_without_exporting_secret(self):
        env_file=Path(self.temp.name)/'private.env'
        env_file.write_text('OPENAI_API_KEY=sk-test-only\n',encoding='utf-8')
        with patch.dict(os.environ,{'MAM_TOAN_AI_PROVIDER':'openai','OPENAI_API_KEY_ENV_FILE':str(env_file)},clear=True):
            self.assertTrue(provider.ready())
            self.assertEqual(provider.key(),'sk-test-only')
            self.assertNotIn('OPENAI_API_KEY',os.environ)
    def test_bad_env_file_fails_closed_without_echoing_content(self):
        env_file=Path(self.temp.name)/'private.env'
        for text in ('OPENAI_API_KEY=sk-first\nOPENAI_API_KEY=sk-second\n','OPENAI_API_KEY=not-a-key\n'):
            env_file.write_text(text,encoding='utf-8')
            with patch.dict(os.environ,{'MAM_TOAN_AI_PROVIDER':'openai','OPENAI_API_KEY_ENV_FILE':str(env_file)},clear=True):
                self.assertFalse(provider.ready())
                self.assertEqual(runtime.metadata()['provider'],'unavailable')
                with self.assertRaises(provider.ProviderError) as error:provider.key()
                self.assertNotIn(text,str(error.exception))
    def test_unavailable_real_ocr_never_returns_mock(self):
        body=runtime.validate_create({'mode':'image','sampleImage':True},self.problem)
        attempt=ai.create(self.db,1,3,{**body,'problemKey':self.problem['key'],'requestKey':'unavailable-ocr'})
        with patch.object(provider,'configured',return_value=True),patch.object(provider,'ready',return_value=False):
            with self.assertRaises(APIError) as error:runtime.transcribe(self.db,ai.owned(self.db,1,attempt['id']))
            self.assertEqual(error.exception.status,503)
            self.assertEqual(self.db.execute('SELECT count(*) FROM ai_calls').fetchone()[0],0)
    def test_unavailable_real_grade_never_returns_mock(self):
        handler=SimpleNamespace(server=SimpleNamespace(native_python_backend=True,database_path=str(Path(self.temp.name)/'main.sqlite3')))
        main=sqlite3.connect(':memory:');session={'student_id':1,'birth_year':2018}
        def route(method,path,body):return ai.dispatch(handler,main,session,method,'/api/v1/ai-feedback'+path,body)
        with patch.dict(os.environ,{'MAM_TOAN_AI_ENABLED':'1','MAM_TOAN_CLEAN_LIBRARY':'1'}),patch.object(provider,'configured',return_value=True),patch.object(provider,'ready',return_value=False),patch('backend.learning_update.membership',return_value='VIP'),patch('backend.platform_api.grade_for_student',return_value=3):
            a=route('POST','/attempts',{'mode':'typed','text':self.problem['sample'],'problemKey':self.problem['key'],'requestKey':'unavailable-grade'})['attempt']
            with self.assertRaises(APIError) as error:route('POST','/attempts/'+a['id']+'/submit',{'text':self.problem['sample'],'confirmed':True})
            self.assertEqual(error.exception.status,503)
            self.assertIsNone(route('GET','/attempts/'+a['id'],None)['attempt']['result'])
        main.close()
    def test_real_grade_result_replay_never_calls_provider_twice(self):
        row=self.attempt()
        def result_provider(problem,text):
            return runtime.grade(self.db,ai.owned(self.db,1,row['id']),text)
        with patch.object(provider,'grade',return_value={**ai.mock_feedback(self.problem,self.problem['sample']),'provider':'openai'}) as fake:
            body={'text':self.problem['sample'],'confirmed':True}
            result=ai.submit(self.db,1,row['id'],body,result_provider)
            again=ai.submit(self.db,1,row['id'],body,result_provider)
            self.assertEqual(result,again);self.assertEqual(fake.call_count,1)
            self.assertEqual(result['provider'],'openai');self.assertEqual(self.db.execute('SELECT count(*) FROM ai_calls').fetchone()[0],1)
    def test_ledger_idempotence_and_reject_changed_payload(self):
        row=self.attempt();calls=[]
        def action():calls.append(1);return {'ok':True}
        for _ in range(2):self.assertEqual(runtime.call(self.db,row,'grade',b'body',action),{'ok':True})
        self.assertEqual(len(calls),1)
        with self.assertRaises(APIError):runtime.call(self.db,row,'grade',b'changed',action)
    def test_failure_committed_no_automatic_retry(self):
        row=self.attempt();calls=[]
        def fail():calls.append(1);raise TimeoutError()
        for _ in range(2):
            with self.assertRaises(APIError):runtime.call(self.db,row,'grade',b'body',fail)
            self.db.rollback()
        self.assertEqual(len(calls),1);self.assertEqual(self.db.execute('SELECT state FROM ai_calls').fetchone()[0],'failed')
    def test_no_db_write_lock_during_network(self):
        row=self.attempt()
        def action():
            with closing(sqlite3.connect(self.path,timeout=.1)) as other, other:other.execute('INSERT INTO ai_usage VALUES(999,?,1)',('test-day',))
            return {'ok':True}
        runtime.call(self.db,row,'grade',b'body',action)
    def test_global_daily_reservation_limit(self):
        for i in range(4):runtime.call(self.db,self.attempt(i),'grade',b'body',lambda:{'ok':True})
        with self.assertRaises(APIError) as error:runtime.call(self.db,self.attempt(5),'grade',b'body',lambda:{'ok':True})
        self.assertEqual(error.exception.status,429)
    def test_delete_during_call_cannot_resurrect_attempt(self):
        row=self.attempt()
        def action():
            with closing(sqlite3.connect(self.path)) as other, other:other.execute('DELETE FROM ai_attempts WHERE id=?',(row['id'],))
            return {'ok':True}
        with self.assertRaises(APIError):runtime.call(self.db,row,'grade',b'body',action)
        self.db.rollback();self.assertEqual(self.db.execute('SELECT count(*) FROM ai_attempts').fetchone()[0],0)
    def test_authenticated_route_offline_image_confirmation_and_ownership(self):
        handler=SimpleNamespace(server=SimpleNamespace(native_python_backend=True,database_path=str(Path(self.temp.name)/'main.sqlite3')))
        main=sqlite3.connect(':memory:');session={'student_id':1,'birth_year':2018}
        def route(method,path,body=None):return ai.dispatch(handler,main,session,method,'/api/v1/ai-feedback'+path,body)
        with patch.dict(os.environ,{'MAM_TOAN_AI_ENABLED':'1','MAM_TOAN_CLEAN_LIBRARY':'1'}),patch.object(provider,'ready',return_value=False),patch('backend.learning_update.membership',return_value='VIP'),patch('backend.platform_api.grade_for_student',return_value=3):
            self.assertTrue(route('GET','')['syntheticOnly'])
            attempt=route('POST','/attempts',{'problemKey':'g3-perimeter','mode':'image','sampleImage':True,'requestKey':'image-fixture'})['attempt'];identity=attempt['id']
            transcription=route('POST',f'/attempts/{identity}/transcribe',{})['transcription']
            self.assertEqual(transcription['provider'],'mock')
            result=route('POST',f'/attempts/{identity}/submit',{'text':transcription['text'],'confirmed':True})['attempt']
            self.assertEqual(result['result']['score'],10)
            session['student_id']=2
            with self.assertRaises(APIError) as error:route('GET',f'/attempts/{identity}')
            self.assertEqual(error.exception.status,404)
        main.close()

if __name__=='__main__':unittest.main()
