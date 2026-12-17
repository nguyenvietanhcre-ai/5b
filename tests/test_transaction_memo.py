import sqlite3
import unittest
from backend.transaction_memo import TransactionMemo


class TransactionMemoTests(unittest.TestCase):
    def setUp(self):
        self.raw = sqlite3.connect(':memory:')
        self.raw.execute('CREATE TABLE facts(id INTEGER PRIMARY KEY,value TEXT)')
        self.raw.executemany('INSERT INTO facts VALUES(?,?)', [(i, str(i)) for i in range(180)])
        self.raw.commit()
        self.db = TransactionMemo(self.raw)

    def tearDown(self):
        self.raw.close()

    def test_reuse_only_in_transaction_and_independent_cursor_positions(self):
        self.db.execute('BEGIN')
        a = self.db.execute('SELECT * FROM facts WHERE id<?', (3,))
        self.assertEqual(a.fetchone(), (0, '0'))
        b = self.db.execute('SELECT * FROM facts WHERE id<?', (3,))
        self.assertEqual(b.fetchall(), [(0, '0'), (1, '1'), (2, '2')])
        self.assertEqual(a.fetchall(), [(1, '1'), (2, '2')])
        self.assertEqual(self.db.stats['hits'], 1)

    def test_write_and_rollback_never_reuse_old_values(self):
        self.db.execute('BEGIN')
        sql = 'SELECT value FROM facts WHERE id=?'
        self.assertEqual(self.db.execute(sql, (1,)).fetchone(), ('1',))
        self.db.execute('UPDATE facts SET value=? WHERE id=?', ('changed', 1))
        self.assertEqual(self.db.execute(sql, (1,)).fetchone(), ('changed',))
        self.db.rollback()
        self.db.execute('BEGIN')
        self.assertEqual(self.db.execute(sql, (1,)).fetchone(), ('1',))

    def test_autocommit_and_nondeterministic_queries_are_not_cached(self):
        for _ in range(2): self.db.execute('SELECT * FROM facts WHERE id=1').fetchall()
        self.assertEqual(self.db.stats['hits'], 0)
        self.db.execute('BEGIN')
        values = [self.db.execute('SELECT random()').fetchone()[0] for _ in range(2)]
        self.assertNotEqual(*values)
        self.assertEqual(self.db.stats['hits'], 0)

    def test_large_result_preserves_streaming_and_all_rows(self):
        self.db.execute('BEGIN')
        cursor = self.db.execute('SELECT * FROM facts ORDER BY id')
        self.assertEqual(len(cursor.fetchmany(2)), 2)
        self.assertEqual(len(cursor.fetchall()), 178)
        self.assertFalse(self.db.cache)

    def test_connections_and_different_principals_never_share_results(self):
        self.db.execute('BEGIN')
        self.assertEqual(self.db.execute('SELECT value FROM facts WHERE id=?', (1,)).fetchone()[0], '1')
        self.assertEqual(self.db.execute('SELECT value FROM facts WHERE id=?', (2,)).fetchone()[0], '2')
        self.db.commit()
        other = TransactionMemo(self.raw)
        self.assertFalse(other.cache)
        self.assertFalse(self.db.cache)

    def test_executemany_and_ddl_invalidate_cache(self):
        self.db.execute('BEGIN')
        self.db.execute('SELECT * FROM facts WHERE id=1').fetchall()
        self.db.executemany('UPDATE facts SET value=? WHERE id=?', [('new', 1)])
        self.assertEqual(self.db.execute('SELECT value FROM facts WHERE id=1').fetchone()[0], 'new')
        self.db.execute('SELECT * FROM facts WHERE id=1').fetchall()
        self.db.execute('CREATE TABLE extra(id)')
        self.assertFalse(self.db.cache)

    def test_byte_and_entry_bounds(self):
        self.db.execute('BEGIN')
        self.db.MAX_ENTRIES = 3
        for i in range(10): self.db.execute('SELECT * FROM facts WHERE id=?', (i,)).fetchall()
        self.assertEqual(len(self.db.cache), 3)
        self.assertLessEqual(self.db.size, self.db.MAX_BYTES)

    def test_safe_read_pragmas_reuse_only_this_transaction_and_observe_mode_changes(self):
        self.db.execute('BEGIN');sql=[];self.raw.set_trace_callback(sql.append)
        for _ in range(10):
            self.assertEqual(self.db.execute('PRAGMA query_only').fetchone()[0],0)
            self.db.execute('PRAGMA database_list').fetchall()
        self.assertEqual(sum(s.upper()=='PRAGMA QUERY_ONLY'for s in sql),1)
        self.assertEqual(sum(s.upper()=='PRAGMA DATABASE_LIST'for s in sql),1)
        self.db.execute('PRAGMA query_only=ON')
        self.assertEqual(self.db.execute('PRAGMA query_only').fetchone()[0],1)
        self.db.execute('PRAGMA query_only=OFF');self.db.rollback()
        self.assertEqual(self.db.execute('PRAGMA query_only').fetchone()[0],0)

    def test_numeric_parameter_types_and_shared_connection_writes(self):
        self.db.execute('BEGIN')
        self.assertEqual(self.db.execute('SELECT typeof(?)',(1,)).fetchone()[0],'integer')
        self.assertEqual(self.db.execute('SELECT typeof(?)',(1.0,)).fetchone()[0],'real')
        self.db.execute('SELECT value FROM facts WHERE id=1').fetchone()
        other=TransactionMemo(self.raw)
        other.execute("UPDATE facts SET value='shared' WHERE id=1")
        self.assertEqual(self.db.execute('SELECT value FROM facts WHERE id=1').fetchone()[0],'shared')


if __name__ == '__main__': unittest.main()
