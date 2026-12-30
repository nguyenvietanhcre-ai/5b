"""Derived revision/cache isolation and real Boss API parity on synthetic data."""
import copy,os,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from backend import boss_board as board,platform_api as api,boss_events as events
from backend.database import execute_sql
from backend.game_read_pool import GameReadPool
import test_boss_shared_decks as fixtures

from contextlib import contextmanager

@contextmanager
def connection(*args,**kwargs):
 # sqlite3's transaction context does not close the connection on Windows.
 db=sqlite3.connect(*args,**kwargs)
 try:
  with db:yield db
 finally:db.close()

MIGRATION=Path(events.__file__).parent/'migrations/0106_boss_board_versions.sql'
THIN='''CREATE TABLE students(id INTEGER PRIMARY KEY,full_name TEXT NOT NULL);
CREATE TABLE boss_events(id TEXT PRIMARY KEY);
CREATE TABLE boss_members(event_id TEXT,student_id INTEGER,grade INTEGER,submitted INTEGER,correct INTEGER,answer_seconds INTEGER,current_payload TEXT,PRIMARY KEY(event_id,student_id));
INSERT INTO students VALUES(1,'Bạn QA');INSERT INTO boss_events VALUES('event-qa');
INSERT INTO boss_members VALUES('event-qa',1,5,1,1,3,'private-question');'''

class BoardRevisionTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.path=Path(self.temp.name)/'board.sqlite3'
  with connection(self.path)as db:db.execute('PRAGMA journal_mode=WAL');db.executescript(THIN);execute_sql(db,MIGRATION.read_text())
  self.pool=GameReadPool(self.path);self.addCleanup(self.pool.close);board.clear();self.mode=patch.dict(os.environ,{'MAM_TOAN_BOSS_BOARD_V1':'1'});self.mode.start();self.addCleanup(self.mode.stop)
 def read(self,pool=None,path=None):
  with api.connect(pool or self.pool)as db:return board.read_many(db,path or self.path,[('event-qa',5)])[('event-qa',5)]
 def value(self):
  with connection(self.path)as db:return db.execute('SELECT version FROM boss_board_versions_v1').fetchone()[0]
 def test_derived_migration_keeps_all_original_cells_and_foreign_keys(self):
  with connection(self.path)as db:
   self.assertEqual(db.execute('SELECT *FROM boss_members').fetchall(),[('event-qa',1,5,1,1,3,'private-question')]);self.assertEqual(db.execute('SELECT *FROM students').fetchall(),[(1,'Bạn QA')]);self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
   self.assertEqual(db.execute("SELECT count(*)FROM sqlite_master WHERE type='trigger'AND name LIKE'boss_board_%'").fetchone()[0],4)
 def test_new_relations_use_pinned_schema_without_catalogue_scan(self):
  from backend.schema_capabilities import RELATIONS
  self.assertTrue({'boss_board_epoch_v1','boss_board_versions_v1'}<=RELATIONS)
  self.read()
  with api.connect(self.pool)as db:
   with patch.object(db,'execute',wraps=db.execute)as execute:
    self.assertTrue(board.enabled(db))
    self.assertFalse(any('sqlite_master'in str(c.args[0]).lower()for c in execute.call_args_list))
 def test_reuses_checked_memo_identity_and_single_pair_matches_batch(self):
  with api.connect(self.pool)as db:
   with patch.object(board,'identity',side_effect=AssertionError('duplicate identity lookup')):
    one=board.read_many(db,self.path,[('event-qa',5)])
    many=board.read_many(db,self.path,[('event-qa',5),('event-qa',4)])
   self.assertEqual(one[('event-qa',5)],many[('event-qa',5)])
 def test_invalidation_only_watched_fields_and_name_global_token(self):
  initial=self.value()
  with connection(self.path)as db:db.execute("UPDATE boss_members SET current_payload='new-private-question'")
  self.assertEqual(self.value(),initial)
  with connection(self.path)as db:db.execute('UPDATE boss_members SET correct=2,answer_seconds=4')
  changed=self.value();self.assertNotEqual(changed,initial)
  with connection(self.path)as db:
   before=db.execute('SELECT names_version FROM boss_board_epoch_v1').fetchone()[0];db.execute("UPDATE students SET full_name='Tên mới QA' WHERE id=1");after=db.execute('SELECT names_version FROM boss_board_epoch_v1').fetchone()[0]
  self.assertNotEqual(before,after);self.assertEqual(self.value(),changed);self.assertEqual(self.read()[0]['full_name'],'Tên mới QA')
 def test_grade_insert_delete_invalidate_both_groups(self):
  self.read();before=self.value()
  with connection(self.path)as db:db.execute('UPDATE boss_members SET grade=4')
  with api.connect(self.pool)as db:
   result=board.read_many(db,self.path,[('event-qa',4),('event-qa',5)]);self.assertEqual(len(result[('event-qa',4)]),1);self.assertEqual(result[('event-qa',5)],())
  with connection(self.path)as db:db.execute('DELETE FROM boss_members')
  with api.connect(self.pool)as db:self.assertEqual(board.read_many(db,self.path,[('event-qa',4)])[('event-qa',4)],())
 def test_warm_cache_is_immutable_and_contains_no_private_fields(self):
  first=self.read();second=self.read();self.assertIs(first,second);self.assertEqual(board.stats()['entries'],1)
  self.assertEqual(set(first[0]),{'student_id','full_name','correct','answer_seconds'})
  with self.assertRaises(TypeError):first[0]['correct']=999
 def test_memory_budget_includes_object_and_unicode_overhead(self):
  import sys
  result=self.read();minimum=sys.getsizeof(result)+sum(sys.getsizeof(r)+sys.getsizeof(dict(r))+sum(sys.getsizeof(k)+sys.getsizeof(v)for k,v in r.items())for r in result)
  self.assertGreaterEqual(board.stats()['bytes'],minimum)
 def test_writer_rollback_never_publishes_uncommitted_board(self):
  with self.assertRaisesRegex(RuntimeError,'rollback'):
   with api.connect(self.path,True)as db:
    db.execute('UPDATE boss_members SET correct=9');self.assertFalse(board.stable_read(db));self.assertEqual(board.read_many(db,self.path,[('event-qa',5)])[('event-qa',5)][0]['correct'],9);self.assertEqual(board.stats()['entries'],0);raise RuntimeError('rollback')
  self.assertEqual(self.read()[0]['correct'],1)
 def test_pinned_reader_and_independent_commit_keep_their_own_revision(self):
  with api.connect(self.pool)as db:
   self.assertTrue(board.stable_read(db));old=board.read_many(db,self.path,[('event-qa',5)])
   with api.connect(self.path,True)as other:other.execute('UPDATE boss_members SET correct=2')
   self.assertEqual(board.read_many(db,self.path,[('event-qa',5)]),old)
  self.assertEqual(self.read()[0]['correct'],2)
 def test_distinct_database_identity_prevents_forced_same_revision_collision(self):
  first=self.read();other=Path(self.temp.name)/'other.sqlite3'
  with connection(self.path)as left,connection(other)as right:left.backup(right)
  with connection(self.path)as left,connection(other)as right:
   epoch=left.execute('SELECT epoch,names_version FROM boss_board_epoch_v1').fetchone();version=left.execute('SELECT version FROM boss_board_versions_v1').fetchone()[0]
   right.execute("UPDATE students SET full_name='Gia đình khác QA'");right.execute('UPDATE boss_members SET correct=7');right.execute('UPDATE boss_board_epoch_v1 SET epoch=?,names_version=?',epoch);right.execute('UPDATE boss_board_versions_v1 SET version=?',(version,))
  pool=GameReadPool(other);self.addCleanup(pool.close);second=self.read(pool,other)
  self.assertNotEqual(first[0]['full_name'],second[0]['full_name']);self.assertEqual(self.read()[0]['correct'],1)
 def test_autocommit_and_cache_eviction_are_safe(self):
  with api.connect(self.path)as db:self.assertFalse(board.stable_read(db));board.read_many(db,self.path,[('event-qa',5)])
  self.assertEqual(board.stats()['entries'],0)
  with patch.object(board,'MAX_ENTRIES',1):
   self.read()
   with api.connect(self.pool)as db:board.read_many(db,self.path,[('event-qa',4)])
   self.assertEqual(board.stats()['entries'],1)
  board.clear()
  with patch.object(board,'MAX_BYTES',1):self.assertEqual(self.read()[0]['correct'],1);self.assertEqual(board.stats()['entries'],0)
 def test_partial_migration_metadata_reverts_reader_instead_of_empty_success(self):
  with api.connect(self.path,True)as db:db.execute('DELETE FROM boss_board_epoch_v1')
  with api.connect(self.pool)as db:
   with self.assertRaises(board.Unavailable):board.read_many(db,self.path,[('event-qa',5)])

class BossBoardApiTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.SharedDeckApiTests('test_get_state_never_builds_bank_or_writes');self.addCleanup(self.f.doCleanups);self.f.setUp();self.pool=GameReadPool(self.f.path,size=2);self.f.server.game_reads=self.pool;self.addCleanup(self.pool.close);board.clear()
  self.clock=patch.object(api.time,'time',side_effect=lambda:self.f.now);self.clock.start();self.addCleanup(self.clock.stop)
 def state(self,client,flag):
  with patch.dict(os.environ,{'MAM_TOAN_BOSS_BOARD_V1':str(flag)}):return client.call('boss/state')
 def same(self,client=None):
  client=client or self.f.clients[0];old=self.state(client,0);new=self.state(client,1);self.assertEqual(old,new);return new
 def test_no_event_and_active_views_match_old_reader(self):
  self.same();self.f.join(self.f.clients[0],1);self.same();self.same(self.f.clients[1])
 def test_private_question_deadline_hp_and_other_profile_are_never_cached(self):
  a=self.f.join(self.f.clients[0],1);self.f.join(self.f.clients[1],2);self.same()
  body={'eventId':a['event']['id'],'claimId':a['gameClaim']['claimId'],'requestKey':'board-answer-001','questionId':a['event']['question']['id'],'answer':'2'}
  self.f.clients[0].call('boss/answer',body);one=self.same();two=self.same(self.f.clients[1]);self.assertEqual(one['event']['hp'],99);self.assertEqual(one['event']['contribution'],1);self.assertEqual(two['event']['contribution'],0);self.assertNotEqual(one['event']['question'],two['event']['question']);self.assertNotIn('answer',two['event']['question']or{})
 def test_shared_board_mine_marker_is_rebuilt_for_each_profile(self):
  a=self.f.join(self.f.clients[0],1);self.f.join(self.f.clients[1],2)
  with api.connect(self.f.path,True)as db:db.execute('UPDATE boss_members SET submitted=1,correct=1,answer_seconds=3 WHERE event_id=?',(a['event']['id'],))
  left=self.same();right=self.same(self.f.clients[1]);self.assertEqual(sum(p['mine']for p in left['event']['leaderboard']),1);self.assertEqual(sum(p['mine']for p in right['event']['leaderboard']),1);self.assertNotEqual(left['event']['leaderboard'],right['event']['leaderboard'])
 def test_name_change_and_zero_correct_are_fresh(self):
  a=self.f.join(self.f.clients[0],1)
  with api.connect(self.f.path,True)as db:db.execute('UPDATE boss_members SET submitted=1,correct=0 WHERE event_id=?',(a['event']['id'],))
  state=self.same();self.assertIsNone(state['event']['gradeRank'])
  with api.connect(self.f.path,True)as db:db.execute("UPDATE students SET full_name='Tên mới Boss QA' WHERE id=(SELECT student_id FROM boss_members WHERE event_id=?LIMIT 1)",(a['event']['id'],))
  self.assertEqual(self.same()['event']['leaderboard'][0]['name'],'Tên mới Boss QA')
 def test_previous_recent_same_event_and_nonparticipant_match(self):
  with patch.object(events,'HP_WEEKDAY',1),patch.object(events,'HP_WEEKEND',1):a=self.f.join(self.f.clients[0],1)
  self.f.clients[0].call('boss/answer',{'eventId':a['event']['id'],'claimId':a['gameClaim']['claimId'],'requestKey':'board-kill-0001','questionId':a['event']['question']['id'],'answer':'2'})
  self.same();self.same(self.f.clients[1]);self.f.now=a['event']['closesAt']//1000+1;self.same();self.same(self.f.clients[1])
 def test_partial_schema_falls_back_to_existing_complete_view(self):
  self.f.join(self.f.clients[0],1);before=self.state(self.f.clients[0],0)
  with api.connect(self.f.path,True)as db:db.execute('DELETE FROM boss_board_epoch_v1')
  self.assertEqual(self.state(self.f.clients[0],1),before)

def jsonable(value):
 import json
 return json.dumps(value,ensure_ascii=False)

if __name__=='__main__':unittest.main()
