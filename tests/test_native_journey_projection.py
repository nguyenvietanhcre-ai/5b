"""Use the actual tenant/namespace adapter against SQLite, including rollback."""
import json,sqlite3,sys,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'cloudflare'))
from sqlite_storage import StorageDatabase
from learning_storage import LearningDatabase
from backend import platform_api as api,student_skill_summary as summary,learning_journey as legacy
from backend.database import execute_sql,BACKEND
from backend.local_pilot import SCHEMA

class Result:
    def __init__(self,cursor):self.columnNames=[c[0]for c in cursor.description or()];self.rows=cursor.fetchall()
    def raw(self):return self.rows
    def one(self):
        if len(self.rows)!=1:raise ValueError('Expected one row')
        return dict(zip(self.columnNames,self.rows[0]))
    def __iter__(self):return iter(dict(zip(self.columnNames,r))for r in self.rows)

class Storage:
    def __init__(self):self.db=sqlite3.connect(':memory:',isolation_level=None);self.sql=self;self.statements=[];self.depth=0
    def exec(self,sql,*params):self.statements.append(sql);return Result(self.db.execute(sql,params))
    def transactionSync(self,callback):
        self.depth+=1;name='qa_'+str(self.depth);self.db.execute('SAVEPOINT '+name)
        try:result=callback();self.db.execute('RELEASE '+name);return result
        except BaseException:self.db.execute('ROLLBACK TO '+name);self.db.execute('RELEASE '+name);raise
        finally:self.depth-=1

class NativeJourneyTests(unittest.TestCase):
    def setUp(self):
        self.storage=Storage();self.addCleanup(self.storage.db.close)
        self.main=StorageDatabase(self.storage);self.main.initialize();self.native=LearningDatabase(self.main)
        def prepare():
            with api.connect(self.native,True)as db:
                for path in sorted((BACKEND/'migrations').glob('*.sql')):execute_sql(db,path.read_text())
                for sql in SCHEMA:db.execute(sql)
                api.seed_catalog(self.native)
                db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(101,'native-qa','QA',5)")
                db.execute("INSERT INTO local_principals VALUES(1,1,101,101,?)",(api.stamp(),))
                self.version=db.execute('SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 LIMIT 1').fetchone()[0]
                self.exam=db.execute("INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status,owner_student_id)VALUES('native-qa','QA exam',5,10,'published',101)").lastrowid
                db.execute('INSERT INTO exam_items(exam_id,position,question_version_id,max_points)VALUES(?,1,?,1)',(self.exam,self.version))
                self.attempt=db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,submitted_at,earned_points,total_points,status)VALUES(?,101,'2026-12-01T00:00:00Z','2026-12-01T00:10:00Z','2026-12-01T00:05:00Z',0,1,'submitted')",(self.exam,)).lastrowid
                db.execute('INSERT INTO exam_answers VALUES(?,?,1,?,0)',(self.attempt,self.exam,'{"answer":"wrong"}'))
            with api.connect(self.main,True)as db:
                db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(1,'main-qa','QA',5)")
                db.execute("INSERT INTO learning_skills VALUES('qa-native','QA skill',5,'[]','',2,80,1,?)",(api.stamp(),))
                db.execute("INSERT INTO learning_question_tags VALUES(?, 'native-core','[\"qa-native\"]','','',NULL,?)",('pilot-version:'+str(self.version),api.stamp()))
        self.main.run(prepare)
        self.handler=SimpleNamespace(server=SimpleNamespace(local_pilot=SimpleNamespace(path=self.native)))
    def read(self):
        def run():
            with api.connect(self.main,True)as db:return summary.read(self.handler,db,1,5)
        return self.main.run(run)
    def test_native_output_matches_legacy_and_stable_read_never_revisits_answers(self):
        def old():
            with api.connect(self.main,True)as db:return legacy.legacy_parent_summary(self.handler,db,1,5)
        expected=self.main.run(old);actual=self.read();actual.pop('revision')
        self.assertEqual(actual,expected)
        self.storage.statements.clear();value=self.read()
        self.assertEqual(value['history'][0]['id'],'pilot:'+str(self.exam))
        self.assertFalse(any('native_learning_exam_answers'in s for s in self.storage.statements))
        self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE'))for s in self.storage.statements))
        self.assertLessEqual(len(self.storage.statements),16)
    def test_native_regrade_and_task_patch_share_current_projection(self):
        initial=self.read();task=initial['tasks'][0]['id']
        def grade():
            with api.connect(self.native,True)as db:
                db.execute('UPDATE exam_answers SET awarded_points=1 WHERE attempt_id=?',(self.attempt,))
                db.execute('UPDATE exam_attempts SET earned_points=1 WHERE id=?',(self.attempt,))
        self.main.run(grade);self.assertFalse(self.read()['tasks'])
        def stale():
            with api.connect(self.main,True)as db:return summary.update_task(self.handler,db,1,5,{'taskId':task,'state':'done','patch':True})
        with self.assertRaises(api.APIError):self.main.run(stale)

    def test_native_withdrawal_and_policy_rebuild_in_one_commit_retract_proof(self):
        self.assertTrue(self.read()['tasks'])
        def change():
            with api.connect(self.native,True)as db:db.execute("UPDATE exam_attempts SET status='in_progress',submitted_at=NULL,earned_points=NULL,total_points=NULL WHERE id=?",(self.attempt,))
            with api.connect(self.main,True)as db:db.execute('UPDATE learning_question_tags SET canonical_key=canonical_key WHERE source_key=?',('pilot-version:'+str(self.version),))
        self.main.run(change);value=self.read()
        self.assertFalse(value['tasks']);self.assertFalse(value['history']);self.assertFalse(value['skills'][0]['evidence'])
    def test_source_outbox_evidence_and_cache_rollback_together(self):
        before=self.read()
        def fail():
            with api.connect(self.native,True)as db:db.execute('UPDATE exam_answers SET awarded_points=1 WHERE attempt_id=?',(self.attempt,))
            with api.connect(self.main,True)as db:summary.read(self.handler,db,1,5)
            raise ValueError('Abort tenant transaction')
        with self.assertRaises(ValueError):self.main.run(fail)
        self.assertEqual(self.read(),before)
        self.assertEqual(self.storage.db.execute('SELECT awarded_points FROM native_learning_exam_answers WHERE attempt_id=?',(self.attempt,)).fetchone()[0],0)
    def test_editorial_tag_removal_retracts_native_evidence(self):
        self.assertTrue(self.read()['tasks'])
        def remove():
            with api.connect(self.main,True)as db:db.execute('DELETE FROM learning_question_tags WHERE source_key=?',('pilot-version:'+str(self.version),))
        self.main.run(remove);self.assertFalse(self.read()['tasks'])

    def test_native_title_and_retake_lineage_changes_refresh_without_old_answer_scan(self):
        self.read()
        def change():
            with api.connect(self.native,True)as db:
                db.execute("UPDATE exams SET title='Corrected title' WHERE id=?",(self.exam,))
                db.execute('INSERT INTO study_retakes VALUES(?,?,?,?,?)',(self.exam,self.exam,self.exam,101,api.stamp()))
        self.main.run(change);changed=self.read()
        self.assertEqual(changed['history'][0]['title'],'Corrected title');self.assertFalse(changed['history'][0]['first'])
        def remove():
            with api.connect(self.native,True)as db:db.execute('DELETE FROM study_retakes WHERE exam_id=?',(self.exam,))
        self.main.run(remove);self.assertTrue(self.read()['history'][0]['first'])

    def test_native_assistance_insert_and_delete_reprojects_main_proof(self):
        self.read();key='pilot:'+str(self.exam);source='pilot-version:'+str(self.version)
        def assist():
            with api.connect(self.main,True)as db:db.execute("INSERT INTO learning_assistance VALUES(?,?,?,'visual',?)",(1,key,source,api.stamp()))
        self.main.run(assist);self.assertEqual(self.read()['skills'][0]['evidence'][0]['assistance'],'visual')
        def remove():
            with api.connect(self.main,True)as db:db.execute('DELETE FROM learning_assistance WHERE student_id=1 AND attempt_key=?',(key,))
        self.main.run(remove);self.assertEqual(self.read()['skills'][0]['evidence'][0]['assistance'],'unknown')

    def test_public_cache_keeps_namespaces_separate_and_never_publishes_rollback(self):
        from backend.practice_inventory_cache import get
        tag=('namespace-qa',5)
        def same_revision():
            for store in (self.main,self.native):
                with api.connect(store,True)as db:db.execute("UPDATE practice_inventory_revision_v1 SET identity='same-test-identity',generation=77 WHERE id=1")
        self.main.run(same_revision)
        def read(store,label):
            with api.connect(store)as db:
                db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                return get(db,tag,lambda:{'value':label})
        self.assertEqual(self.main.run(lambda:read(self.main,'main')),{'value':'main'})
        self.assertEqual(self.main.run(lambda:read(self.native,'native')),{'value':'native'})
        def abort():
            with api.connect(self.main,True)as db:
                db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
                self.assertEqual(read(self.main,'rolled-back'),{'value':'rolled-back'})
            raise ValueError('Abort source edit')
        with self.assertRaises(ValueError):self.main.run(abort)
        def commit():
            with api.connect(self.main,True)as db:db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
        self.main.run(commit)
        self.assertEqual(self.main.run(lambda:read(self.main,'committed')),{'value':'committed'})

    def test_schema_probe_is_read_only_and_cannot_resolve_main_only_tables(self):
        from backend.schema_capabilities import schema_probe
        self.storage.db.execute('CREATE TABLE private_main_only(id INTEGER)')
        with api.connect(self.native)as db:
            self.assertFalse(schema_probe(db,'private_main_only','table').fetchone())
            self.assertFalse(schema_probe(db,'private_main_only').fetchone())
            self.assertTrue(schema_probe(db,'family_accounts','table').fetchone())
        with api.connect(self.main)as db:self.assertTrue(schema_probe(db,'private_main_only','table').fetchone())

    def test_nested_read_schema_does_not_survive_rolled_back_outer_ddl(self):
        from backend.schema_capabilities import schema_probe
        from backend.schema_registry import clear
        clear();self.addCleanup(clear)
        def readonly(name):
            with api.connect(self.main)as db:
                db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                return bool(schema_probe(db,name,'table').fetchone())
        self.assertFalse(self.main.run(lambda:readonly('schema_transient')))
        def rejected():
            with api.connect(self.main,True)as db:db.execute('CREATE TABLE schema_transient(id INTEGER)')
            self.assertTrue(readonly('schema_transient'))
            raise ValueError('Synthetic outer rollback')
        with self.assertRaises(ValueError):self.main.run(rejected)
        def committed():
            with api.connect(self.main,True)as db:db.execute('CREATE TABLE schema_other(id INTEGER)')
        self.main.run(committed)
        self.assertFalse(self.main.run(lambda:readonly('schema_transient')))
        self.assertTrue(self.main.run(lambda:readonly('schema_other')))

    def test_known_structure_refreshes_after_rollback_without_runtime_metadata_reads(self):
        from backend.schema_capabilities import schema_probe
        def exists():
            with api.connect(self.main)as db:return bool(schema_probe(db,'family_accounts','table').fetchone())
        self.assertTrue(exists());before=len(self.storage.statements)
        for _ in range(20):self.assertTrue(exists())
        self.assertFalse(any('sqlite_master'in s.lower()or'table_list'in s.lower()for s in self.storage.statements[before:]))
        def rejected():
            with api.connect(self.main,True)as db:db.execute('DROP TABLE family_accounts')
            self.assertFalse(exists())
            raise ValueError('Synthetic schema rollback')
        with self.assertRaises(ValueError):self.main.run(rejected)
        self.assertTrue(exists())

    def test_room_control_identifiers_stay_isolated_from_main_routes(self):
        rid='a'*32
        def insert():
            with api.connect(self.main,True)as db:
                db.execute('INSERT INTO game_room_routes_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?)',('qa:duel:'+rid,'duel',rid,'ABC123','qa',5,'room-v1','waiting','b'*32,'{}',0))
        self.main.run(insert)
        def read():
            with api.connect(self.native)as db:return db.execute('SELECT count(*) FROM game_room_routes_v1').fetchone()[0]
        self.assertEqual(self.main.run(read),0)
        names={row[0]for row in self.storage.db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'native_learning_game_room_%'")}
        self.assertTrue({'native_learning_game_room_routes_v1','native_learning_game_room_routes_waiting_v1','native_learning_game_room_admissions_v1','native_learning_game_room_control_due_v1'}<=names)
