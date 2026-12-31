import unittest,sqlite3
from contextlib import closing
class ReadPoolSafetyTests(unittest.TestCase):
 def test_reused_reader_cannot_write_and_writer_still_enforces_foreign_keys(self):
  import tempfile
  from pathlib import Path
  from backend.game_read_pool import GameReadPool,GameWritePool
  with tempfile.TemporaryDirectory()as tmp:
   p=Path(tmp)/'pool.sqlite3'
   with closing(sqlite3.connect(p))as db,db:db.executescript('CREATE TABLE parent(id PRIMARY KEY);CREATE TABLE child(id PRIMARY KEY,parent_id REFERENCES parent(id));')
   reader=GameReadPool(p);writer=GameWritePool(p)
   try:
    for _ in range(2):
     with self.assertRaises(sqlite3.OperationalError):
      with reader.connect()as db:db.execute('INSERT INTO parent VALUES(1)')
    with self.assertRaises(sqlite3.IntegrityError):
     with writer.connect(True)as db:db.execute('INSERT INTO child VALUES(1,999)')
    with writer.connect(True)as db:db.execute('INSERT INTO parent VALUES(1)')
    with reader.connect()as db:self.assertEqual(db.execute('SELECT count(*)FROM parent').fetchone()[0],1)
   finally:reader.close();writer.close()

if __name__=='__main__':unittest.main()
