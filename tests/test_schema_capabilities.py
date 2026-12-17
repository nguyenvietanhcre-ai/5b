import sqlite3,unittest
from backend.schema_capabilities import schema_probe

class SchemaCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE family_accounts(id INTEGER PRIMARY KEY,private TEXT)')
        self.db.execute("INSERT INTO family_accounts VALUES(1,'must not be read')")
        self.db.execute('CREATE VIEW entitlements AS SELECT id FROM family_accounts')
    def test_table_view_and_missing_distinctions_without_reading_rows(self):
        sql=[];self.db.set_trace_callback(sql.append)
        self.assertTrue(schema_probe(self.db,'family_accounts','table').fetchone())
        self.assertFalse(schema_probe(self.db,'entitlements','table').fetchone())
        self.assertTrue(schema_probe(self.db,'entitlements','view').fetchone())
        self.assertTrue(schema_probe(self.db,'entitlements').fetchone())
        self.assertFalse(schema_probe(self.db,'students','table').fetchone())
        self.assertTrue(all('SQLITE_MASTER'in s.upper()for s in sql))
        self.assertFalse(any('TABLE_LIST'in s.upper()for s in sql))
    def test_external_ddl_and_rollback_are_immediately_visible(self):
        self.db.commit();self.db.execute('BEGIN')
        self.db.execute('CREATE TABLE qa_later(id INTEGER)')
        self.assertTrue(schema_probe(self.db,'qa_later','table').fetchone())
        self.db.rollback();self.assertFalse(schema_probe(self.db,'qa_later','table').fetchone())
        self.db.execute('CREATE TABLE qa_later(id INTEGER)')
        self.assertTrue(schema_probe(self.db,'qa_later','table').fetchone())
    def test_index_and_trigger_checks_keep_old_semantics(self):
        self.db.execute('CREATE INDEX qa_index ON family_accounts(private)')
        self.db.execute('CREATE TRIGGER qa_trigger AFTER INSERT ON family_accounts BEGIN SELECT 1;END')
        for name in ('qa_index','qa_trigger'):
            self.assertTrue(schema_probe(self.db,name).fetchone())
            self.assertFalse(schema_probe(self.db,name,'table').fetchone())
    def test_probe_name_is_not_executable_sql(self):
        self.assertFalse(schema_probe(self.db,"x');DROP TABLE family_accounts;--",'table').fetchone())
        self.assertTrue(schema_probe(self.db,'family_accounts','table').fetchone())

    def test_transaction_capabilities_share_one_probe_and_invalidate_ddl_and_rollback(self):
        from backend.transaction_memo import TransactionMemo
        self.db.commit();memo=TransactionMemo(self.db);memo.execute('BEGIN');sql=[];self.db.set_trace_callback(sql.append)
        for _ in range(10):
            self.assertTrue(schema_probe(memo,'family_accounts','table').fetchone())
            self.assertTrue(schema_probe(memo,'entitlements','view').fetchone())
            self.assertFalse(schema_probe(memo,'students','table').fetchone())
        self.assertEqual(sum('SELECT name,type FROM sqlite_master'in s for s in sql),1)
        self.assertFalse(any('TABLE_LIST'in s.upper()for s in sql))
        memo.execute('CREATE TABLE students(id INTEGER)')
        self.assertTrue(schema_probe(memo,'students','table').fetchone())
        memo.rollback();self.assertFalse(schema_probe(memo,'students','table').fetchone())
        memo.execute('CREATE TABLE students(id INTEGER)');memo.commit();memo.execute('BEGIN')
        self.assertTrue(schema_probe(memo,'students','table').fetchone())

    def test_capabilities_do_not_cross_database_or_autocommit_boundaries(self):
        from backend.transaction_memo import TransactionMemo
        one=TransactionMemo(self.db);self.db.commit()
        self.assertFalse(schema_probe(one,'students','table').fetchone())
        self.db.execute('CREATE TABLE students(id INTEGER)')
        self.assertTrue(schema_probe(one,'students','table').fetchone())
        other=sqlite3.connect(':memory:');self.addCleanup(other.close);other.execute('BEGIN')
        self.assertFalse(schema_probe(TransactionMemo(other),'students','table').fetchone())
