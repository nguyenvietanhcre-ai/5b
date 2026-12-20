"""F03 golden room facts and producer atomicity; synthetic SQLite only."""
import copy,itertools,json,random,sqlite3,unittest
from pathlib import Path
from unittest.mock import patch
from backend import group_game_results as facts

ROOT=Path(__file__).resolve().parents[1]

class GroupGameResultsTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
        self.db.executescript('''PRAGMA foreign_keys=ON;
          CREATE TABLE students(id INTEGER PRIMARY KEY);
          CREATE TABLE student_companions(student_id INTEGER PRIMARY KEY,xp INTEGER NOT NULL);
          INSERT INTO students VALUES(1),(2),(3);INSERT INTO student_companions VALUES(1,40),(2,50),(3,60);
        '''+(ROOT/'backend/migrations/0021_group_games.sql').read_text())
        self.db.executescript((ROOT/'backend/migrations/0102_group_game_results_v1.sql').read_text())

    def put(self,rid,room,*,status='finished',mode='capture_flag',code=None,verb='INSERT'):
        self.db.execute(verb+' INTO group_game_rooms VALUES(?,?,?,?,?,?,?)',(rid,code or rid.upper(),mode,5,status,json.dumps(room),1))

    def actual(self,rid):return {r['student_id']:r['outcome']for r in self.db.execute('SELECT student_id,outcome FROM group_game_results_v1 WHERE room_id=?',(rid,))}

    def enable(self):
        while not facts.backfill(self.db,limit=4)['complete']:pass
        self.db.execute('UPDATE group_game_result_work_v1 SET enabled=1')

    def test_golden_winner_forfeit_bot_and_pool_combinations(self):
        flags=[None,False,True,0,1,'','0',[],[1],{}, {'x':1}]
        winners=[None,1,2,-1,0,True,False,1.0,'1','',[],{}]
        for i,(winner,forfeit)in enumerate(itertools.product(winners,flags)):
            room={'players':[{'studentId':1,'forfeited':forfeit},{'studentId':2},{'studentId':-1,'isBot':True}],'winnerId':winner,'hasCompanions':bool(i%2),'pool':'sgk'if i%2 else'legacy'}
            self.put(str(i),room,mode='capture_flag'if i%2 else'animal_race')
            self.assertEqual(self.actual(str(i)),facts.classify('capture_flag','finished',room),(winner,forfeit))
            facts.project(self.db,str(i));self.assertEqual(self.actual(str(i)),facts.classify('capture_flag','finished',room))
        self.assertEqual(self.db.execute('SELECT count(*)FROM students').fetchone()[0],3)
        self.assertEqual(self.db.execute('SELECT sum(xp)FROM student_companions').fetchone()[0],150)
        self.assertEqual(self.db.execute('SELECT count(*)FROM group_game_rewards').fetchone()[0],0)

    def test_duplicate_identity_first_player_and_numeric_legacy_ids(self):
        room={'players':[{'studentId':1.0,'forfeited':False},{'studentId':True,'forfeited':True},{'studentId':'2'},{'studentId':2},{'studentId':-5},{'studentId':1.5}],'winnerId':None}
        self.put('dup',room);self.assertEqual(self.actual('dup'),{1:'draw',2:'draw',-5:'draw'})
        self.assertEqual(self.actual('dup'),facts.classify('animal_race','finished',room))

    def test_correction_same_timestamp_mode_and_status_retract_facts(self):
        room={'players':[{'studentId':1},{'studentId':2}],'winnerId':1};self.put('a',room)
        room['winnerId']=2
        self.db.execute('UPDATE group_game_rooms SET payload_json=?WHERE id=?',(json.dumps(room),'a'))
        self.assertEqual(self.actual('a'),{1:'lose',2:'win'})
        self.db.execute("UPDATE group_game_rooms SET status='cancelled'WHERE id='a'");self.assertEqual(self.actual('a'),{})
        self.db.execute("UPDATE group_game_rooms SET status='finished',mode='animal_race'WHERE id='a'");self.assertEqual(self.actual('a'),{1:'lose',2:'win'})
        self.db.execute("DELETE FROM group_game_rooms WHERE id='a'");self.assertEqual(self.actual('a'),{})

    def test_replace_code_and_ignore_are_exact_even_without_foreign_keys(self):
        self.db.commit();self.db.execute('PRAGMA foreign_keys=OFF')
        self.put('a',{'players':[{'studentId':1}],'winnerId':1},code='SHARED')
        self.put('b',{'players':[{'studentId':2}],'winnerId':None},code='SHARED',verb='INSERT OR IGNORE')
        self.assertEqual(self.actual('a'),{1:'win'});self.assertEqual(self.actual('b'),{})
        self.put('b',{'players':[{'studentId':2}],'winnerId':None},code='SHARED',verb='INSERT OR REPLACE')
        self.assertEqual(self.actual('a'),{});self.assertEqual(self.actual('b'),{2:'draw'})
        self.put('c',{'players':[{'studentId':3}],'winnerId':3})
        self.db.execute("UPDATE OR REPLACE group_game_rooms SET code='SHARED'WHERE id='c'")
        self.assertEqual(self.actual('b'),{});self.assertEqual(self.actual('c'),{3:'win'})

    def test_update_identifier_conflict_removes_both_old_rosters(self):
        self.put('move',{'players':[{'studentId':3}],'winnerId':3})
        self.db.execute("UPDATE group_game_rooms SET id='moved'WHERE id='move'")
        self.assertEqual(self.actual('move'),{});self.assertEqual(self.actual('moved'),{3:'win'})
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.db.commit();self.db.execute('PRAGMA foreign_keys=OFF')
        self.put('a',{'players':[{'studentId':1}],'winnerId':1})
        self.put('b',{'players':[{'studentId':2}],'winnerId':2})
        self.db.execute("UPDATE OR REPLACE group_game_rooms SET id='b'WHERE id='a'")
        self.assertEqual(self.actual('a'),{});self.assertEqual(self.actual('b'),{1:'win'})

    def test_backfill_restart_and_mutation_behind_cursor(self):
        self.db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=0')
        for i in range(10):self.put(str(i),{'players':[{'studentId':1}],'winnerId':1})
        self.db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=1')
        self.assertFalse(facts.backfill(self.db,limit=4)['complete'])
        self.db.execute("UPDATE group_game_rooms SET payload_json=?WHERE id='0'",(json.dumps({'players':[{'studentId':2}],'winnerId':None}),))
        image=sqlite3.connect(':memory:');self.addCleanup(image.close);image.row_factory=sqlite3.Row;self.db.commit();self.db.backup(image)
        while not facts.backfill(image,limit=4)['complete']:pass
        self.assertEqual({r[0]:r[1]for r in image.execute("SELECT student_id,outcome FROM group_game_results_v1 WHERE room_id='0'")},{2:'draw'})
        self.assertEqual(image.execute('SELECT count(*)FROM group_game_results_v1').fetchone()[0],10)

    def test_disabled_capture_falls_back_and_rebuild_restores_current_counts(self):
        self.put('a',{'players':[{'studentId':1}],'winnerId':1});self.enable()
        self.assertEqual(facts.counts(self.db,1),{'wins':1,'losses':0,'draws':0})
        facts.disable(self.db)
        self.db.execute("UPDATE group_game_rooms SET payload_json=?WHERE id='a'",(json.dumps({'players':[{'studentId':2}],'winnerId':2}),))
        self.assertEqual(facts.counts(self.db,1),{'wins':0,'losses':0,'draws':0})
        self.assertEqual(facts.counts(self.db,2),{'wins':1,'losses':0,'draws':0})
        self.db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=1');self.enable()
        self.assertEqual(facts.counts(self.db,2),facts.legacy_counts(self.db,2))

    def test_owner_summary_never_reads_foreign_payloads_and_no_writes(self):
        for i in range(1000):self.put(str(i),{'players':[{'studentId':2}],'winnerId':2,'unrelatedPayload':'foreign '*20})
        self.put('mine',{'players':[{'studentId':1}],'winnerId':None});self.enable()
        facts.counts(self.db,1);queries=[];before=self.db.total_changes;self.db.set_trace_callback(queries.append)
        self.assertEqual(facts.counts(self.db,1),{'wins':0,'losses':0,'draws':1})
        self.db.set_trace_callback(None)
        self.assertFalse(any('payload_json'in q for q in queries));self.assertEqual(self.db.total_changes,before)
        self.assertTrue(any('group_game_results_v1'in q for q in queries))

    def test_unchanged_save_and_timestamp_only_update_do_not_rewrite_facts(self):
        self.put('a',{'players':[{'studentId':1}],'winnerId':1});self.db.commit()
        before=[tuple(r)for r in self.db.execute('SELECT *FROM group_game_results_v1')]
        revision=self.db.execute('SELECT capture_revision FROM group_game_result_work_v1').fetchone()[0]
        self.db.execute("UPDATE group_game_rooms SET updated_at=2 WHERE id='a'")
        self.assertEqual(before,[tuple(r)for r in self.db.execute('SELECT *FROM group_game_results_v1')])
        self.assertEqual(revision,self.db.execute('SELECT capture_revision FROM group_game_result_work_v1').fetchone()[0])

    def test_real_finish_rewards_and_facts_rollback_together(self):
        from backend.group_games import GroupGames
        engine=object.__new__(GroupGames)
        room={'id':'a','mode':'capture_flag','status':'intermission','players':[{'studentId':sid,'forfeited':False,'correct':3-sid,'totalTimeMs':1000,'lastStepAt':0,'seat':sid}for sid in(1,2)],'questions':[]}
        self.put('a',room,status='intermission');self.db.commit()
        self.db.execute("CREATE TRIGGER qa_reward_abort BEFORE INSERT ON group_game_rewards BEGIN SELECT RAISE(ABORT,'synthetic award failure');END;")
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:engine._finish(self.db,copy.deepcopy(room),10000,'target_reached',1)
        self.assertEqual(self.db.execute("SELECT status FROM group_game_rooms WHERE id='a'").fetchone()[0],'intermission')
        self.assertEqual(self.actual('a'),{});self.assertEqual(self.db.execute('SELECT sum(xp)FROM student_companions').fetchone()[0],150)
        self.db.execute('DROP TRIGGER qa_reward_abort')
        with self.db:engine._finish(self.db,copy.deepcopy(room),10000,'target_reached',1)
        self.assertEqual(self.actual('a'),{1:'win',2:'lose'})
        rewards=[tuple(r)for r in self.db.execute('SELECT *FROM group_game_rewards')];xp=self.db.execute('SELECT sum(xp)FROM student_companions').fetchone()[0]
        finished=json.loads(self.db.execute("SELECT payload_json FROM group_game_rooms WHERE id='a'").fetchone()[0])
        with self.db:engine._finish(self.db,finished,10001,'target_reached',1)
        self.assertEqual(rewards,[tuple(r)for r in self.db.execute('SELECT *FROM group_game_rewards')]);self.assertEqual(xp,self.db.execute('SELECT sum(xp)FROM student_companions').fetchone()[0])

    def test_parent_summary_duels_unchanged_and_include_games_false_skips_game_reader(self):
        from backend import family_personal,public_article_progress,study_retake
        self.db.executescript("CREATE TABLE duels(id TEXT PRIMARY KEY,status TEXT);CREATE TABLE duel_players(duel_id TEXT,student_id INTEGER,outcome TEXT);INSERT INTO duels VALUES('d','completed');INSERT INTO duel_players VALUES('d',1,'draw'),('d',2,'win');")
        self.put('a',{'players':[{'studentId':1}],'winnerId':1});self.enable()
        with patch.object(public_article_progress,'study_counts',return_value={'completedLessons':0}),patch.object(study_retake,'continuation',return_value=None):
            self.assertEqual(family_personal.summary(self.db,{'student_id':1})['games'],{'wins':1,'losses':0,'draws':1,'total':2})
            with patch.object(facts,'counts',side_effect=AssertionError('No game reader for profile-only view')):
                shown=family_personal.summary(self.db,{'student_id':1},include_games=False)
                self.assertNotIn('games',shown)

    def test_source_fk_failure_preserves_rooms_facts_and_rewards(self):
        self.put('a',{'players':[{'studentId':1}],'winnerId':1},code='SHARED')
        self.db.execute("INSERT INTO group_game_rewards VALUES('a',1,'capture_flag',1,3,1)");self.db.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.put('b',{'players':[{'studentId':2}],'winnerId':2},code='SHARED',verb='INSERT OR REPLACE')
        self.assertEqual(self.actual('a'),{1:'win'});self.assertEqual(self.actual('b'),{})
        self.assertEqual(self.db.execute('SELECT count(*)FROM group_game_rewards').fetchone()[0],1)

    def test_negative_rowids_and_moved_rows_are_not_lost_by_backfill(self):
        self.db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=0')
        for rowid in(-10,0,10):
            self.db.execute('INSERT INTO group_game_rooms(rowid,id,code,mode,grade,status,payload_json,updated_at)VALUES(?,?,?,\'capture_flag\',5,\'finished\',?,1)',(rowid,str(rowid),str(rowid),json.dumps({'players':[{'studentId':1}],'winnerId':1})))
        self.db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=1')
        self.assertFalse(facts.backfill(self.db,limit=1)['complete'])
        self.db.execute("UPDATE group_game_rooms SET rowid=-20 WHERE id='10'")
        while not facts.backfill(self.db,limit=1)['complete']:pass
        self.assertEqual(self.db.execute('SELECT COUNT(*)FROM group_game_results_v1').fetchone()[0],3)

if __name__=='__main__':unittest.main()
