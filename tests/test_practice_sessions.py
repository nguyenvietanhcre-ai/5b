import sqlite3,unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from backend import practice_sessions as clock
from backend import platform_api as api

class PracticeClockTests(unittest.TestCase):
 def setUp(self):
  self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
  self.db.execute('CREATE TABLE students(id INTEGER PRIMARY KEY)');self.db.execute('INSERT INTO students VALUES(1)')
  self.db.executescript((Path(clock.__file__).parent/'migrations/0063_practice_sessions.sql').read_text())
  self.db.execute('CREATE TABLE online_intervals(id INTEGER PRIMARY KEY,student_id INTEGER,started_at TEXT,last_seen_at TEXT,ended_at TEXT)')
  self.db.execute('CREATE TABLE exams(id INTEGER PRIMARY KEY,duration_minutes INTEGER)');self.db.execute('INSERT INTO exams VALUES(10,30)')
  self.db.execute('CREATE TABLE exam_attempts(id INTEGER PRIMARY KEY,due_at TEXT)');self.db.execute("INSERT INTO exam_attempts VALUES(20,'2030-01-01T00:30:00Z')")
  self.attempt={'id':20,'status':'in_progress','due_at':'2030-01-01T00:30:00Z'}
  self.owned=patch.object(api,'owned_attempt',return_value=self.attempt);self.owned.start();self.addCleanup(self.owned.stop)
  self.tick=patch.object(clock.time,'time',return_value=1893456000);self.now=self.tick.start();self.addCleanup(self.tick.stop)
  self.session={'student_id':1}
 def act(self,name,body=None):return clock.dispatch(self.db,self.session,'POST','/api/v1/practice-sessions/main/10/'+name,body or {})
 def test_manual_pause_counts_only_active_time_and_resume_rebases_deadline(self):
  self.assertEqual(self.act('resume')['remainingMs'],1800000)
  self.now.return_value+=7
  self.assertEqual(self.act('pause')['remainingMs'],1793000)
  self.now.return_value+=86400
  self.assertEqual(clock.projection(self.db,'main',10)['remainingMs'],1793000)
  self.assertEqual(self.act('resume')['remainingMs'],1793000)
  self.assertEqual(self.db.execute('select due_at from exam_attempts').fetchone()[0],'2030-01-02T00:30:00Z')
 def test_disconnect_freezes_at_last_confirmed_checkpoint_and_heartbeat_cannot_resume(self):
  self.act('resume');self.now.return_value+=5;self.assertEqual(self.act('heartbeat')['remainingMs'],1795000)
  self.now.return_value+=clock.LEASE_SECONDS+1
  self.assertEqual(clock.projection(self.db,'main',10)['runState'],'paused')
  self.assertEqual(self.act('heartbeat')['remainingMs'],1795000)
  self.assertEqual(self.act('heartbeat')['runState'],'paused')
 def test_client_cannot_grant_time_and_finished_clock_stays_finished(self):
  with self.assertRaises(api.APIError):self.act('resume',{'remainingMs':999999999})
  self.act('resume');self.now.return_value+=3;clock.finish(self.db,'main',10)
  self.attempt['status']='submitted';self.assertEqual(self.act('resume')['runState'],'submitted')
 def test_clock_never_goes_negative(self):
  self.act('resume');self.db.execute('update practice_sessions_v3 set remaining_ms=1000');self.now.return_value+=2
  self.assertEqual(clock.projection(self.db,'main',10)['remainingMs'],0)
 def test_read_projection_does_not_write_or_start_a_transaction(self):
  self.act('resume');self.db.commit();self.now.return_value+=clock.LEASE_SECONDS+1
  self.assertEqual(clock.projection(self.db,'main',10)['runState'],'paused');self.assertFalse(self.db.in_transaction)
 def test_school_resume_keeps_immutable_source_deadline_and_uses_sidecar(self):
  self.db.execute('CREATE TABLE school_exam_attempts(id TEXT PRIMARY KEY,student_id INTEGER,due_at TEXT,submitted_at TEXT,snapshot TEXT)')
  key='abcdef'*5+'ab';due='2030-01-01T00:30:00Z'
  self.db.execute('INSERT INTO school_exam_attempts VALUES(?,1,?,NULL,?)',(key,due,'{"duration":30}'))
  self.db.execute("CREATE TRIGGER fixed_due BEFORE UPDATE OF due_at ON school_exam_attempts BEGIN SELECT RAISE(ABORT,'immutable');END")
  path='/api/v1/practice-sessions/school/'+key+'/'
  clock.dispatch(self.db,self.session,'POST',path+'resume',{})
  self.now.return_value+=5;clock.dispatch(self.db,self.session,'POST',path+'pause',{})
  self.now.return_value+=86400;shown=clock.dispatch(self.db,self.session,'POST',path+'resume',{})
  self.assertEqual(shown['remainingMs'],1795000);self.assertEqual(self.db.execute('select due_at from school_exam_attempts').fetchone()[0],due)
  self.assertFalse(clock.expired(self.db,'school',key,due))

if __name__=='__main__':unittest.main()
