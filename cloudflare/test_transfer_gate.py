"""Empty-store gating must remain live across DDL, rollback and instances."""
import ast,sqlite3,unittest
from pathlib import Path
from types import SimpleNamespace
import transfer
from test_storage import FakeStorage

class TransferGateTests(unittest.TestCase):
    def setUp(self):
        self.storage=FakeStorage();self.addCleanup(self.storage.db.close)
        self.database=SimpleNamespace(storage=self.storage)
    def same(self):
        expected=bool(transfer.table_names(self.database));self.storage.writes.clear()
        actual=transfer.has_user_tables(self.database)
        self.assertEqual(actual,expected)
        self.assertEqual(len(self.storage.writes),1)
        self.assertTrue(self.storage.writes[0].rstrip().endswith('LIMIT 1'))
        return actual
    def test_empty_store_stays_closed(self):self.assertFalse(self.same())
    def test_runtime_tables_and_views_do_not_open_import_gate(self):
        self.storage.db.executescript('CREATE TABLE _cf_meta(n);CREATE TABLE __cf_internal(n);CREATE VIEW public_view AS SELECT 1;')
        self.assertFalse(self.same())
    def test_regular_and_case_sensitive_runtime_like_names_match_existing_contract(self):
        for name in('owned','_CF_meta','prefix__cf_meta',"a'quoted",'odd%_name'):
            with self.subTest(name=name):
                self.storage.db.execute('CREATE TABLE "'+name.replace('"','""')+'"(value)')
                self.assertTrue(self.same())
                self.storage.db.execute('DROP TABLE "'+name.replace('"','""')+'"')
    def test_create_drop_and_rollback_are_immediately_visible(self):
        self.assertFalse(self.same());self.storage.db.execute('BEGIN');self.storage.db.execute('CREATE TABLE owned(n)');self.assertTrue(self.same());self.storage.db.execute('ROLLBACK');self.assertFalse(self.same())
        self.storage.db.execute('CREATE TABLE owned(n)');self.storage.db.execute('BEGIN');self.storage.db.execute('DROP TABLE owned');self.assertFalse(self.same());self.storage.db.execute('ROLLBACK');self.assertTrue(self.same())
    def test_committed_schema_changes_and_new_adapter_do_not_use_stale_cache(self):
        self.storage.db.execute('CREATE TABLE owned(n)');self.assertTrue(self.same());other=SimpleNamespace(storage=self.storage);self.assertTrue(transfer.has_user_tables(other));self.storage.db.execute('DROP TABLE owned');self.assertFalse(transfer.has_user_tables(other));self.assertFalse(self.same())
    def test_sqlite_sequence_remains_a_user_export_table(self):
        self.storage.db.executescript('CREATE TABLE owned(id INTEGER PRIMARY KEY AUTOINCREMENT);DROP TABLE owned;')
        self.assertEqual(transfer.table_names(self.database),['sqlite_sequence']);self.assertTrue(self.same())
    def test_virtual_table_and_shadow_relations_count_as_tables(self):
        self.storage.db.execute('CREATE VIRTUAL TABLE owned USING fts5(text)');self.assertTrue(self.same())
    def test_large_catalog_does_not_materialize_all_relations_or_read_learner_rows(self):
        self.storage.db.execute('CREATE TABLE owned(id INTEGER PRIMARY KEY,value)');self.storage.db.execute("INSERT INTO owned VALUES(1,'fake-private')")
        for i in range(300):self.storage.db.execute(f'CREATE INDEX idx_{i} ON owned(value)')
        before=self.storage.db.total_changes;self.assertTrue(self.same());self.assertEqual(self.storage.db.total_changes,before)
        self.assertNotIn('FROM owned',self.storage.writes[0]);self.assertIn('SELECT 1 FROM sqlite_master',self.storage.writes[0])
    def test_distinct_stores_do_not_share_positive_or_negative_state(self):
        another=FakeStorage();self.addCleanup(another.db.close);other=SimpleNamespace(storage=another);self.storage.db.execute('CREATE TABLE owned(n)');self.assertTrue(self.same());self.assertFalse(transfer.has_user_tables(other));another.db.execute('CREATE TABLE independent(n)');self.assertTrue(transfer.has_user_tables(other))
    def test_storage_errors_propagate_instead_of_treating_error_as_empty(self):
        class Broken:
            def exec(self,*args):raise sqlite3.OperationalError('synthetic unavailable')
        with self.assertRaises(sqlite3.OperationalError):transfer.has_user_tables(SimpleNamespace(storage=SimpleNamespace(sql=Broken())))
    def test_disabled_transfer_short_circuits_the_catalog(self):
        worker=Path(transfer.__file__).with_name('backend_worker.py');tree=ast.parse(worker.read_text(encoding='utf-8-sig'));node=next(n for n in ast.walk(tree)if isinstance(n,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='pending_import'for t in n.targets))
        code=compile(ast.Expression(node.value),'request-gate','eval')
        class NoProbe:
            @staticmethod
            def has_user_tables(database):raise AssertionError('Disabled transfer must not query schema')
        owner=SimpleNamespace(env=SimpleNamespace(TRANSFER_ENABLED='false',MAM_TOAN_CLEAN_LIBRARY='1'),clean_is_ready=lambda:True,database=self.database)
        self.assertFalse(eval(code,{'self':owner,'transfer':NoProbe,'getattr':getattr}))
        owner.clean_is_ready=lambda:False;self.assertTrue(eval(code,{'self':owner,'transfer':NoProbe,'getattr':getattr}))

if __name__=='__main__':unittest.main()
