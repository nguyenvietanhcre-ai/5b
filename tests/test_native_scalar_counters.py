"""Real RAM SQLite, scalar counter parity and concurrent collection."""
import sqlite3,threading,unittest
from unittest.mock import patch
from backend import sql_metrics as m

class NativeScalarCounters(unittest.TestCase):
 def test_reads_empty_fetches_failed_statements_and_triggered_writes_have_exact_counts(self):
  c=m.Collector(True)
  with patch.object(m,'NATIVE',c):
   db=m.connect(':memory:')
   db.executescript('CREATE TABLE a(id PRIMARY KEY);CREATE TABLE b(id);CREATE TRIGGER copy AFTER INSERT ON a BEGIN INSERT INTO b VALUES(NEW.id);END;')
   c.series.clear()
   with m.scope(c,'http.exam'):
    self.assertIsNone(db.execute('SELECT id FROM a').fetchone())
    self.assertEqual(db.execute('SELECT id FROM a').fetchall(),[])
    db.execute('INSERT INTO a VALUES(1)')
    self.assertEqual(list(db.execute('SELECT id FROM b')),[(1,)])
    with self.assertRaises(sqlite3.IntegrityError):db.execute('INSERT INTO a VALUES(1)')
   row=c.snapshot()['series']['http.exam']
   self.assertEqual((row['execAttempts'],row['execErrors'],row['fetchedRows'],row['logicalChanges']),(5,1,1,2))
   self.assertEqual(row['scopes'],1);db.close()
 def test_concurrent_scalars_keep_exact_totals_and_fixed_cardinality(self):
  c=m.Collector(True,limit=1)
  with patch.object(m,'NATIVE',c):
   def work():
    for _ in range(1000):m.native_count('http.exam','execAttempts',1)
   threads=[threading.Thread(target=work)for _ in range(8)]
   for t in threads:t.start()
   for t in threads:t.join()
   self.assertEqual(c.snapshot()['series']['http.exam']['execAttempts'],8000)
   m.native_count('private-student@example.invalid','execAttempts',1)
   self.assertEqual(len(c.series),1);self.assertEqual(c.dropped,1)
   self.assertNotIn('private-student',str(c.snapshot()))
 def test_observer_failures_do_not_change_sql_result_or_original_exception(self):
  c=m.Collector(True)
  with patch.object(m,'NATIVE',c),patch.object(c,'add',side_effect=RuntimeError('fake observer failure')):
   db=m.connect(':memory:');self.assertEqual(db.execute('SELECT 7').fetchone(),(7,))
   with self.assertRaises(sqlite3.OperationalError):db.execute('SELECT missing FROM absent')
   db.close()
