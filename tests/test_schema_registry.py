import sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from backend import schema_registry as registry
from backend.schema_capabilities import schema_probe
from backend.transaction_memo import TransactionMemo

class SchemaRegistryTests(unittest.TestCase):
    def setUp(self):
        root=Path('/qa/test-databases')if Path('/qa').exists()else Path(__file__).resolve().parents[2]/'test-databases';root.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup);registry.clear();self.addCleanup(registry.clear)
        self.path=Path(self.temp.name)/'main.sqlite3';self.db=sqlite3.connect(self.path);self.addCleanup(self.db.close)
        self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('CREATE TABLE family_accounts(id INTEGER)');self.db.commit()
        self.key,self.guard=registry.identity(self.path)
    def reader(self):
        self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
        return TransactionMemo(self.db,schema_key=self.key,schema_guard=self.guard,read_only=True)
    def test_cold_writer_probes_names_without_scanning_all_relations(self):
        self.db.execute('BEGIN IMMEDIATE');memo=TransactionMemo(self.db,schema_key=self.key,schema_guard=self.guard)
        sql=[];self.db.set_trace_callback(sql.append)
        for _ in range(20):self.assertTrue(schema_probe(memo,'family_accounts','table').fetchone())
        self.assertFalse(schema_probe(memo,'missing_optional','table').fetchone())
        self.assertEqual(sql.count('PRAGMA schema_version'),1)
        self.assertFalse(any(q.startswith('SELECT name,type FROM sqlite_master')for q in sql))
        self.assertEqual(len([q for q in sql if q.startswith('SELECT 1 FROM sqlite_master')]),2)
        self.db.rollback()
    def test_version_checked_once_per_snapshot_and_structure_reused(self):
        one=self.reader();sql=[];self.db.set_trace_callback(sql.append)
        for _ in range(30):self.assertTrue(schema_probe(one,'family_accounts','table').fetchone())
        self.assertEqual(sum('PRAGMA schema_version'in s for s in sql),1)
        self.assertEqual(sum('FROM sqlite_master'in s for s in sql),1)
        one.rollback();two=self.reader();sql.clear()
        for _ in range(30):self.assertTrue(schema_probe(two,'family_accounts','table').fetchone())
        self.assertEqual(sum('PRAGMA schema_version'in s for s in sql),1)
        self.assertFalse(any('FROM sqlite_master'in s or 'TABLE_LIST'in s.upper()for s in sql))
    def test_external_committed_ddl_refreshes_next_snapshot(self):
        one=self.reader();self.assertFalse(schema_probe(one,'students','table').fetchone());one.rollback()
        with closing(sqlite3.connect(self.path))as writer:writer.execute('CREATE TABLE students(id INTEGER)');writer.commit()
        two=self.reader();self.assertTrue(schema_probe(two,'students','table').fetchone())
    def test_uncommitted_ddl_does_not_publish_even_when_version_is_reused(self):
        one=self.reader();self.assertFalse(schema_probe(one,'students','table').fetchone());one.rollback()
        writer=sqlite3.connect(self.path);self.addCleanup(writer.close)
        memo=TransactionMemo(writer,schema_key=self.key,schema_guard=self.guard);memo.execute('BEGIN IMMEDIATE');memo.execute('CREATE TABLE students(id INTEGER)')
        self.assertTrue(schema_probe(memo,'students','table').fetchone());memo.rollback()
        memo.execute('BEGIN IMMEDIATE');memo.execute('CREATE TABLE other_table(id INTEGER)')
        self.assertFalse(schema_probe(memo,'students','table').fetchone());self.assertTrue(schema_probe(memo,'other_table','table').fetchone());memo.commit()
        two=self.reader();self.assertFalse(schema_probe(two,'students','table').fetchone());self.assertTrue(schema_probe(two,'other_table','table').fetchone())
    def test_same_version_in_different_database_does_not_share_relations(self):
        one=self.reader();self.assertTrue(schema_probe(one,'family_accounts','table').fetchone());one.rollback()
        path=Path(self.temp.name)/'other.sqlite3'
        with closing(sqlite3.connect(path))as other:
            other.execute('CREATE TABLE unrelated(id INTEGER)');other.commit();other.execute('PRAGMA query_only=ON');other.execute('BEGIN')
            key,guard=registry.identity(path);memo=TransactionMemo(other,schema_key=key,schema_guard=guard,read_only=True)
            self.assertFalse(schema_probe(memo,'family_accounts','table').fetchone())

if __name__=='__main__':unittest.main()
