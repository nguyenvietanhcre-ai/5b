"""Legacy adapter compensation/transaction invariants on synthetic SQLite.

Run only after staging, after the F16 formal process has stopped. Real Workerd
RPC-context, physical-counter and route/race tests remain separate gates.
"""
import copy,sqlite3,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];SOURCE=ROOT/'cloudflare/legacy_selective/modules'
import importlib.util
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'cloudflare'))
from backend.arena import Arena
from backend.platform_api import APIError
# Compile the immutable artifacts directly: SourceFileLoader writes __pycache__
# into MODULES on CI and would correctly violate the exact package-scope test.
spec=importlib.util.spec_from_file_location('legacy_storage_under_test',SOURCE/'sqlite_storage.py');storage=importlib.util.module_from_spec(spec);sys.modules[spec.name]=storage
exec(compile((SOURCE/'sqlite_storage.py').read_text(encoding='utf-8'),str(SOURCE/'sqlite_storage.py'),'exec'),storage.__dict__)
spec=importlib.util.spec_from_file_location('legacy_writer_policy_under_test',SOURCE/'request_policy.py');policy=importlib.util.module_from_spec(spec)
exec(compile((SOURCE/'request_policy.py').read_text(encoding='utf-8'),str(SOURCE/'request_policy.py'),'exec'),policy.__dict__);known_writer=policy.known_writer

class Cursor:
    def __init__(self,cursor):self.columnNames=[r[0]for r in cursor.description or()];self.rows=cursor.fetchall()
    def raw(self):return self.rows
    def __iter__(self):return iter(dict(zip(self.columnNames,r))for r in self.rows)
    def one(self):
        if len(self.rows)!=1:raise ValueError('Expected one row')
        return dict(zip(self.columnNames,self.rows[0]))
class Engine:
    def __init__(self):self.db=sqlite3.connect(':memory:',isolation_level=None);self.sql=self;self.writes=[];self.depth=0
    def exec(self,sql,*args):self.writes.append(sql);return Cursor(self.db.execute(sql,args))
    def transactionSync(self,callback):
        self.depth+=1;name='synthetic_storage_'+str(self.depth);self.db.execute('SAVEPOINT '+name)
        try:
            result=callback();self.db.execute('RELEASE '+name);return result
        except BaseException:
            self.db.execute('ROLLBACK TO '+name);self.db.execute('RELEASE '+name);raise
        finally:self.depth-=1

class Invariants(unittest.TestCase):
    def setUp(self):
        self.engine=Engine();self.arena=Arena();self.db=storage.StorageDatabase(self.engine,self.arena);self.engine.exec("CREATE TABLE cloudflare_arena_rooms(bucket TEXT,room_key TEXT,payload TEXT,PRIMARY KEY(bucket,room_key))");self.db.enable_room_journal()
        self.engine.exec('CREATE TABLE synthetic_ledger(id INTEGER PRIMARY KEY,value TEXT)')
    def tearDown(self):
        self.assertIsNone(storage.REQUEST_SCOPE.get());self.assertFalse(self.db._active_room_journals);self.assertFalse(self.db._room_versions);self.engine.db.close()
    def rows(self):return self.engine.db.execute('SELECT *FROM synthetic_ledger ORDER BY id').fetchall()
    def rooms(self,n=5):
        def create():
            with self.db.connect(True):
                for i in range(n):self.arena.rooms[str(i)]={'code':str(i),'id':'id-'+str(i),'players':{'a':{'hp':100,'answers':{0:'A'}}},'questions':[{'id':i,'answer':'fake'}for i in range(20)]}
        self.db.run(create)
    def test_ping_scope_never_deepcopies_or_serializes_untouched_five_hundred_rooms(self):
        self.rooms(500);before=len(self.engine.writes)
        with patch.object(storage.copy,'deepcopy',side_effect=AssertionError('Whole-map copy')):
            self.assertEqual(self.db.run(lambda:storage.Connection(self.db).execute('SELECT 9').fetchone()[0]),9)
        self.assertFalse(any(s.startswith(('INSERT INTO cloudflare_arena_rooms','DELETE FROM cloudflare_arena_rooms'))for s in self.engine.writes[before:]))
    def test_one_nested_mutation_copies_and_persists_one_room(self):
        self.rooms(500);before=len(self.engine.writes);copied=[];real=copy.deepcopy
        def record(value,*args,**kw):
            if isinstance(value,dict)and'players'in value:copied.append(value['id'])
            return real(value,*args,**kw)
        def change():self.arena._before_room(self.arena.rooms['7']);self.arena.rooms['7']['players']['a']['hp']=80
        with patch.object(storage.copy,'deepcopy',side_effect=record):self.db.run(change)
        self.assertEqual(copied,['id-7']);self.assertEqual(sum(s.startswith('INSERT INTO cloudflare_arena_rooms')for s in self.engine.writes[before:]),1)
    def test_exception_restores_nested_integer_answer_keys_and_persisted_cache(self):
        self.rooms();before=copy.deepcopy(self.arena.rooms);saved=dict(self.db._persisted_rooms)
        def fail():
            with self.db.connect(True):
                self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['answers'][1]='B';raise APIError('Synthetic rejection')
        with self.assertRaises(APIError):self.db.run(fail)
        self.assertEqual(self.arena.rooms,before);self.assertEqual(self.db._persisted_rooms,saved)
    def test_nested_atomic_failure_only_restores_inner_room(self):
        self.rooms()
        def outer():
            with self.db.connect(True)as raw:
                self.arena._before_room(self.arena.rooms['0']);self.arena.rooms['0']['players']['a']['hp']=90
                def inner():self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['hp']=1;raise APIError('Inner rejection')
                with self.assertRaises(APIError):raw.atomic(inner)
        self.db.run(outer);self.assertEqual(self.arena.rooms['0']['players']['a']['hp'],90);self.assertEqual(self.arena.rooms['1']['players']['a']['hp'],100)
    def test_external_preparation_preserves_an_independent_other_commit_on_failure(self):
        self.rooms();key=('synthetic-external',)
        def other():self.arena._before_room(self.arena.rooms['2']);self.arena.rooms['2']['players']['a']['hp']=77
        def perform():self.assertFalse(storage.REQUEST_SCOPE.get().transaction);self.db.run(other);return True
        def request():
            if key not in storage.REQUEST_SCOPE.get().crypto:raise storage.NeedsExternal(key,perform)
            with self.db.connect(True):
                self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['hp']=1;raise APIError('Request rejection')
        with self.assertRaises(APIError):self.db.run(request)
        self.assertEqual(self.arena.rooms['1']['players']['a']['hp'],100);self.assertEqual(self.arena.rooms['2']['players']['a']['hp'],77)
    def test_independent_newer_commit_owns_same_room_over_older_journal(self):
        self.rooms()
        def other():self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['hp']=77
        def request():self.arena._before_room(self.arena.rooms['1']);self.db.run(other);raise APIError('Older request rejection')
        with self.assertRaises(APIError):self.db.run(request)
        self.assertEqual(self.arena.rooms['1']['players']['a']['hp'],77)
    def test_map_add_remove_retire_and_source_change_rollback(self):
        self.rooms();before=copy.deepcopy(self.arena.rooms)
        def fail():
            with self.db.connect(True):
                self.arena.retired['id-1']=self.arena.rooms.pop('1');self.arena.rooms['new']={'id':'new','code':'new'}
                self.arena._before_room(self.arena.rooms['2']);self.arena.rooms['2']['questions'][0]['answer']='bad';raise APIError('Rejected')
        with self.assertRaises(APIError):self.db.run(fail)
        self.assertEqual(self.arena.rooms,before);self.assertEqual(self.arena.retired,{})
    def test_known_writer_once_unknown_writer_replays_and_default_metadata_survives_trigger(self):
        self.engine.exec('CREATE TABLE synthetic_audit(id INTEGER PRIMARY KEY)');self.engine.exec('CREATE TRIGGER synthetic_insert AFTER INSERT ON synthetic_ledger BEGIN INSERT INTO synthetic_audit VALUES(NEW.id);END')
        for known,identity,expected in((True,1,1),(False,2,2)):
            calls=[]
            def request():
                calls.append(1)
                with self.db.connect()as raw:raw.execute('SELECT count(*)FROM synthetic_ledger').fetchone()
                with self.db.connect(True)as raw:
                    result=raw.execute('INSERT INTO synthetic_ledger VALUES(?,?)',(identity,'once'));self.assertEqual((result.lastrowid,result.rowcount),(identity,1))
            self.db.run(request,known_writer=known);self.assertEqual(len(calls),expected)
        self.assertEqual(self.rows(),[(1,'once'),(2,'once')]);self.assertEqual(self.engine.db.execute('SELECT count(*)FROM synthetic_audit').fetchone()[0],2)
    def test_known_writer_explicit_commit_keeps_committed_segment_only(self):
        def request():
            with self.db.connect(True)as raw:
                if not raw.execute('SELECT 1 FROM synthetic_ledger WHERE id=1').fetchone():raw.execute("INSERT INTO synthetic_ledger VALUES(1,'committed')");raw.commit()
                raw.execute("INSERT INTO synthetic_ledger VALUES(2,'rejected')");raise APIError('Rejected')
        with self.assertRaises(APIError):self.db.run(request,known_writer=True)
        self.assertEqual(self.rows(),[(1,'committed')])
    def test_candidate_epoch_invalidates_on_attempted_write_with_and_transaction_boundaries(self):
        raw=storage.Connection(self.db);start=raw.transaction_revision;self.assertFalse(raw.in_transaction)
        self.db.run(lambda:raw.execute('SELECT 1').fetchone());self.assertEqual(raw.transaction_revision,start)
        def fail():
            self.assertTrue(raw.in_transaction);raw.execute("INSERT INTO synthetic_ledger VALUES(1,'rejected')");raise APIError('Rollback')
        with self.assertRaises(APIError):self.db.run(fail,known_writer=True)
        self.assertGreater(raw.transaction_revision,start);self.assertFalse(raw.in_transaction);self.assertEqual(self.rows(),[])
        current=raw.transaction_revision
        self.db.run(lambda:raw.execute('WITH one AS(SELECT 1)SELECT *FROM one').fetchall())
        self.assertGreater(raw.transaction_revision,current)

class Routes(unittest.TestCase):
    def test_only_reviewed_legacy_writers_selected(self):
        for route in('/api/v1/arena','/api/v1/exams/12/answers','/api/v1/school-exams/attempts/'+'a'*32+'/submit'):
            self.assertTrue(known_writer('POST',route));self.assertFalse(known_writer('GET',route))
        for route in('/api/family/login','/api/staff/email/prepare','/api/v1/practice-ai/jobs/'+'a'*32+'/confirm','/api/v1/exams/x/answers','/api/v1/exams/12/answers/more'):
            self.assertFalse(known_writer('POST',route))

if __name__=='__main__':unittest.main(verbosity=2)
