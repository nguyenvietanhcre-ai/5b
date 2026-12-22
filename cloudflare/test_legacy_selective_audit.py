"""Synthetic SQLite tests; run only after the active F16 formal has ended."""
import ast,hashlib,importlib.util,json,sqlite3,sys,types,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];PACKAGE=ROOT/'cloudflare/legacy_selective';MODULES=PACKAGE/'modules'

class APIError(Exception):
    def __init__(self,message,status=400):super().__init__(message);self.status=status


class Result:
    def __init__(self,cursor):
        self.names=[c[0]for c in cursor.description]if cursor.description else[]
        self.rows=[tuple(row)for row in cursor.fetchall()]
    def __iter__(self):return iter(dict(zip(self.names,row))for row in self.rows)
    def raw(self):return iter(self.rows)
    def one(self):
        if len(self.rows)!=1:raise AssertionError('Expected one row')
        return dict(zip(self.names,self.rows[0]))


class Engine:
    def __init__(self,db):self.db=db
    def exec(self,sql,*args):return Result(self.db.execute(sql,args))


class Database:
    def __init__(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.storage=types.SimpleNamespace(sql=Engine(self.db));self.depth=0
    def transaction(self,callback):
        outer=self.depth==0;self.depth+=1
        if outer:self.db.execute('BEGIN IMMEDIATE')
        try:
            result=callback()
            if outer:self.db.commit()
            return {'result':result}
        except BaseException:
            if outer:self.db.rollback()
            raise
        finally:self.depth-=1


def module(name,code):
    value=types.ModuleType(name);sys.modules[name]=value
    exec(compile(code,'<synthetic-'+name+'>','exec'),value.__dict__)
    return value


class FullCellAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved={name:sys.modules.get(name)for name in('backend','backend.platform_api','sqlite_storage','transfer','release_audit','legacy_sql_audit_policy','legacy_sql_bounded_audit')}
        package=types.ModuleType('backend');package.__path__=[];sys.modules['backend']=package
        api=types.ModuleType('backend.platform_api');api.APIError=APIError;sys.modules[api.__name__]=api
        adapter=types.ModuleType('sqlite_storage');adapter.Connection=lambda database:database.db;sys.modules[adapter.__name__]=adapter
        transfer=types.ModuleType('transfer')
        transfer.table_names=lambda database:[row['name']for row in database.storage.sql.exec("SELECT name FROM sqlite_master WHERE type='table'ORDER BY name")]
        transfer.bookmark=lambda database:'synthetic-recovery-point'
        sys.modules['transfer']=transfer
        old=PACKAGE/'reference_audit.py'
        module('release_audit',old.read_text(encoding='utf-8'))
        cls.policy=module('legacy_sql_audit_policy',(MODULES/'legacy_sql_audit_policy.py').read_text())
        cls.audit=module('legacy_sql_bounded_audit',(MODULES/'legacy_sql_bounded_audit.py').read_text())

    @classmethod
    def tearDownClass(cls):
        for name,prior in cls.saved.items():
            if prior is None:sys.modules.pop(name,None)
            else:sys.modules[name]=prior

    def setUp(self):
        self.database=Database();self.addCleanup(self.database.db.close);db=self.database.db
        db.executescript('''CREATE TABLE schema_migrations(name TEXT PRIMARY KEY,applied_at TEXT);
INSERT INTO schema_migrations VALUES('old.sql','2026-12-01');
CREATE TABLE business(id INTEGER PRIMARY KEY AUTOINCREMENT,integer_value INTEGER,real_value REAL,text_value TEXT,blob_value BLOB,nullable);
CREATE INDEX existing_business_index ON business(integer_value);
CREATE TRIGGER existing_business_trigger AFTER UPDATE ON business BEGIN SELECT 1;END;
CREATE TABLE school_source_chunks(name TEXT,part INTEGER,data BLOB,sha256 TEXT,PRIMARY KEY(name,part))WITHOUT ROWID;''')
        db.execute('CREATE TABLE opaque_rows(k BLOB PRIMARY KEY,v TEXT)WITHOUT ROWID')
        for key in (b'\x00\xff',b'\x01\x00',b'\xff\xff'):
            db.execute('INSERT INTO opaque_rows VALUES(?,?)',(key,'Synthetic opaque key'))
        for i in range(9):
            db.execute('INSERT INTO business(integer_value,real_value,text_value,blob_value,nullable)VALUES(?,?,?,?,?)',
                       (2**62+i,1.125+i,'Dữ liệu giả '+str(i),bytes([0,255,i]),None))
        for i in range(5):
            blob=(b'full synthetic BLOB\x00\xff'+bytes([i]))*3500
            db.execute('INSERT INTO school_source_chunks VALUES(?,?,?,?)',('Đề giả.pdf',i,blob,hashlib.sha256(blob).hexdigest()))
        db.commit();self.identity='a'*40

    def baseline(self):
        results=[]
        for _ in range(100):
            result=self.audit.begin(self.database,self.identity,max_rows=2);results.append(result)
            if result['complete']:break
        self.assertTrue(result['complete']);self.assertGreater(len(results),1)
        self.assertTrue(all(r['rowsThisBatch']<=2 and not r['accountRowsDownloaded']for r in results))
        state=self.audit.require_complete(self.database,self.identity)
        self.assertTrue(state['fullBlobFingerprints']);self.assertIn('sqlite_sequence',state['tables'])
        self.assertNotIn('Dữ liệu giả',json.dumps(state,ensure_ascii=False))
        return state

    def compare(self):
        for _ in range(100):
            result=self.audit.compare(self.database,self.identity,max_rows=2)
            if result['complete']:return result
        self.fail('Bounded comparison did not finish')

    def test_all_typed_cells_full_blobs_schema_and_sequence_match(self):
        self.baseline();result=self.compare()
        self.assertEqual(result['status'],'passed');self.assertTrue(result['oldRowsAndValuesPreserved'])
        self.assertFalse(result['accountRowsDownloaded'])
        self.assertEqual(self.audit.finalize(self.database,self.identity),result)
        self.assertTrue(self.database.db.execute('SELECT is_open FROM release_audit_baselines WHERE release_id=?',(self.identity,)).fetchone()[0])

    def test_equal_length_source_corruption_with_same_stored_digest_is_detected(self):
        self.baseline();db=self.database.db
        before=db.execute('SELECT data,sha256 FROM school_source_chunks WHERE part=2').fetchone()
        changed=bytes([before[0][0]^1])+before[0][1:]
        db.execute('UPDATE school_source_chunks SET data=?WHERE part=2',(changed,));db.commit()
        result=self.compare();self.assertEqual(result['status'],'failed')
        self.assertIn('school_source_chunks',result['unexpectedMissingOrChangedRows'])
        with self.assertRaises(APIError):self.audit.finalize(self.database,self.identity)

    def test_changed_business_row_and_sql_object_are_detected(self):
        self.baseline();db=self.database.db
        db.execute("UPDATE business SET text_value='changed synthetic'WHERE id=1")
        db.executescript('DROP TRIGGER existing_business_trigger;CREATE TRIGGER existing_business_trigger AFTER UPDATE ON business BEGIN SELECT 2;END;')
        result=self.compare();self.assertEqual(result['status'],'failed')
        bad=result['unexpectedMissingOrChangedRows'];self.assertIn('business',bad);self.assertIn('schema:trigger:existing_business_trigger',bad)

    def test_only_declared_derived_and_migration_rows_may_be_added(self):
        self.baseline();db=self.database.db
        db.executescript('CREATE TABLE group_game_results_v1(room_id TEXT PRIMARY KEY);INSERT INTO group_game_results_v1 VALUES(\'fake\');')
        db.execute("INSERT INTO schema_migrations VALUES('allowed-sql-only.sql','2026-12-22')");db.commit()
        result=self.compare();self.assertEqual(result['status'],'passed');self.assertEqual(result['newRowsInExistingTables'],{'schema_migrations':1})

    def test_unexpected_added_business_table_is_rejected(self):
        self.baseline();self.database.db.execute('CREATE TABLE unexpected_business(id INTEGER)');self.database.db.commit()
        result=self.compare();self.assertEqual(result['status'],'failed');self.assertIn('unexpected_business',result['unexpectedMissingOrChangedRows'])

    def test_missing_game_facts_returns_readiness409_before_SQL_query(self):
        from unittest.mock import patch
        facts=types.ModuleType('backend.group_game_results');facts.available=lambda db:False
        with patch.dict(sys.modules,{'backend.group_game_results':facts}):
            helper=types.ModuleType('legacy_game_release_readiness_test')
            exec(compile((MODULES/'legacy_sql_game_release.py').read_text(),'<bundled-readiness>','exec'),helper.__dict__)
            with self.assertRaises(APIError)as error:helper.require_ready(self.database,self.identity)
            self.assertEqual(error.exception.status,409)

    def test_partial_baseline_and_invalid_identity_never_authorize_finalize(self):
        with self.assertRaises(APIError):self.audit.begin(self.database,'invalid')
        self.audit.begin(self.database,self.identity,max_rows=1)
        with self.assertRaises(APIError):self.audit.require_complete(self.database,self.identity)
        with self.assertRaises(APIError):self.audit.finalize(self.database,self.identity)


if __name__=='__main__':unittest.main(verbosity=2)
