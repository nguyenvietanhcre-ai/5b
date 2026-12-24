import os,unittest
from unittest.mock import patch
from backend import boss_board as board,platform_api as api
import test_boss_board as board_fixtures
from test_boss_board import THIN,MIGRATION
from backend.database import execute_sql

class BossBoardBoundaryTests(unittest.TestCase):
 setUp=board_fixtures.BossBoardApiTests.setUp
 state=board_fixtures.BossBoardApiTests.state
 same=board_fixtures.BossBoardApiTests.same
 def test_rank_fifty_and_fifty_one_match_complete_legacy_order(self):
  c=self.f.clients[0];a=self.f.join(c,1);event=a['event']['id']
  with api.connect(self.f.path,True)as db:
   current=db.execute('SELECT student_id FROM boss_members WHERE event_id=?',(event,)).fetchone()[0];db.execute('UPDATE boss_members SET submitted=1,correct=1,answer_seconds=20 WHERE event_id=?',(event,))
   for i in range(50):
    sid=db.execute('INSERT INTO students(student_code,full_name,grade_level)VALUES(?,?,5)',('f11-rank-'+str(i),'Bạn QA '+str(i))).lastrowid
    db.execute('INSERT INTO boss_members(event_id,student_id,grade,submitted,correct,answer_seconds)VALUES(?,?,5,2,2,10)',(event,sid))
   last=sid
   sid=db.execute("INSERT INTO students(student_code,full_name,grade_level)VALUES('f11-other-grade','Khối khác QA',4)").lastrowid;db.execute('INSERT INTO boss_members(event_id,student_id,grade,submitted,correct,answer_seconds)VALUES(?,?,4,30,30,0)',(event,sid))
  result=self.same(c);self.assertEqual(result['event']['gradeRank'],51);self.assertEqual(len(result['event']['leaderboard']),50);self.assertEqual(sum(p['mine']for p in result['event']['leaderboard']),0)
  with api.connect(self.f.path,True)as db:db.execute('UPDATE boss_members SET correct=0 WHERE event_id=?AND student_id=?',(event,last))
  result=self.same(c);self.assertEqual(result['event']['gradeRank'],50);self.assertEqual(sum(p['mine']for p in result['event']['leaderboard']),1)
 def test_member_grade_is_preserved_separately_from_current_profile_grade(self):
  a=self.f.join(self.f.clients[0],1)
  with api.connect(self.f.path,True)as db:db.execute('UPDATE boss_members SET grade=4,submitted=1,correct=1 WHERE event_id=?',(a['event']['id'],))
  result=self.same();self.assertEqual(result['event']['grade'],4);self.assertEqual(result['event']['leaderboardGrade'],4)
 def test_wrong_answer_and_later_timeout_keep_private_feedback_and_deadline(self):
  a=self.f.join(self.f.clients[0],1);c=self.f.clients[0]
  c.call('boss/answer',{'eventId':a['event']['id'],'claimId':a['gameClaim']['claimId'],'requestKey':'board-wrong-001','questionId':a['event']['question']['id'],'answer':'1'})
  result=self.same();self.assertEqual(result['event']['hp'],100);self.assertEqual(result['event']['submitted'],1);self.assertEqual(result['event']['contribution'],0)
  self.f.now+=64;c.call('boss/advance',{'eventId':a['event']['id'],'claimId':a['gameClaim']['claimId']});result=self.same();self.assertEqual(result['event']['timedOut'],1)

class BossBoardNamespaceTests(unittest.TestCase):
 def test_real_root_and_learning_adapters_have_distinct_revision_caches(self):
  import sys
  from pathlib import Path
  sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'cloudflare'))
  from sqlite_storage import StorageDatabase
  from learning_storage import LearningDatabase
  from test_storage import FakeStorage
  storage=FakeStorage();self.addCleanup(storage.db.close);root=StorageDatabase(storage);native=LearningDatabase(root);board.clear()
  def seed():
   for target in(root,native):
    with api.connect(target,True)as db:execute_sql(db,THIN.replace(';',';\n'));execute_sql(db,MIGRATION.read_text())
  root.run(seed)
  def collide():
   with api.connect(root)as db:
    epoch=tuple(db.execute('SELECT epoch,names_version FROM boss_board_epoch_v1').fetchone());version=db.execute('SELECT version FROM boss_board_versions_v1').fetchone()[0]
   with api.connect(native,True)as db:db.execute("UPDATE students SET full_name='Native QA'");db.execute('UPDATE boss_board_epoch_v1 SET epoch=?,names_version=?',epoch);db.execute('UPDATE boss_board_versions_v1 SET version=?',(version,))
  root.run(collide)
  def read(target):
   with api.connect(target)as db:
    self.assertTrue(board.stable_read(db));return board.read_many(db,target,[('event-qa',5)])[('event-qa',5)][0]['full_name']
  self.assertEqual(root.run(lambda:read(root)),'Bạn QA');self.assertEqual(root.run(lambda:read(native)),'Native QA');self.assertEqual(board.stats()['entries'],2)

if __name__=='__main__':unittest.main()
