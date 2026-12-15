import time,secrets,unittest
from contextlib import contextmanager
from unittest.mock import patch
import test_practice_cursor as fixture
from test_platform_api import Client
from backend import platform_api as api,practice_exam_read as reads,capacity_worker

class OwnedExamReadTests(unittest.TestCase):
 setUp=fixture.PracticePersistenceTests.setUp
 def test_read_snapshot_is_query_only_and_drafts_are_never_cached(self):
  commands=[];real=api.connect
  @contextmanager
  def traced(*args,**kwargs):
   with real(*args,**kwargs)as db:
    db.set_trace_callback(commands.append)
    yield db
  with patch.object(api,'connect',traced):first=self.client.call('exams/'+self.exam['id'])['exam']
  self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','BEGIN IMMEDIATE'))for s in commands))
  self.assertIn('PRAGMA query_only=ON',commands)
  self.client.call('exams/'+self.exam['id']+'/answers',{'position':1,'answer':self.exam['questions'][0]['options'][0],'revision':first['revision']})
  second=self.client.call('exams/'+self.exam['id'])['exam']
  self.assertNotEqual(first['answers'],second['answers'])
  self.assertEqual(first['questions'],second['questions'])
 def expire(self):
  with api.connect(self.path,True)as db:
   db.execute("UPDATE exam_attempts SET started_at='1999-12-31T23:30:00Z',due_at='2000-01-01T00:00:00Z' WHERE exam_id=?",(self.exam['id'],))
   db.execute("UPDATE practice_sessions_v3 SET state='running',remaining_ms=0,checkpoint_at=?,lease_until=? WHERE provider='main' AND attempt_key=?",(time.time(),time.time()+18,self.exam['id']))
 def test_due_read_hands_off_without_writing_then_owner_grades_once(self):
  self.expire();self.client.server.defer_wallet_sync=True
  with self.assertRaises(reads.CoordinatorRequired):reads.read(self.client,int(self.exam['id']))
  with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT status FROM exam_attempts WHERE exam_id=?',(self.exam['id'],)).fetchone()[0],'in_progress')
  self.client.server.defer_wallet_sync=False
  first=self.client.call('exams/'+self.exam['id'])['exam']
  self.assertTrue(first['submittedAt']);second=self.client.call('exams/'+self.exam['id'])['exam']
  self.assertEqual(first['submittedAt'],second['submittedAt'])
 def test_foreign_student_cannot_read_owned_pinned_questions(self):
  other=Client(self.client.server)
  other.call('auth/register',{'login':'reader-'+secrets.token_hex(6),'password':secrets.token_urlsafe(18),'name':'Bạn khác','birthYear':api.academic()[0]-10})
  with self.assertRaises(api.APIError)as error:other.call('exams/'+self.exam['id'])
  self.assertEqual(error.exception.status,404)
 def test_only_full_exam_get_routes_are_stateless(self):
  self.assertTrue(capacity_worker.eligible('/api/v1/exams/123'))
  for path in ('/api/v1/exams/123/answers','/api/v1/exams/123/submit','/api/v1/exams/123/cursor','/api/v1/arena','/api/v1/boss/state'):
   self.assertFalse(capacity_worker.eligible(path))
