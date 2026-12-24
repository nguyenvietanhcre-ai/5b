import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
from backend.sql_metrics import Collector,scope
from sql_meter import MeterSql


class Cursor:
    columnNames=['n']
    def __init__(self):self.rowsRead=0;self.rowsWritten=2;self.i=0
    def __iter__(self):
        while self.i<3:
            self.i+=1;self.rowsRead+=1;yield {'n':self.i}
    def raw(self):
        return Raw(self)
    def next(self):
        if self.i==3:return SimpleNamespace(done=True)
        self.i+=1;self.rowsRead+=1;return SimpleNamespace(done=False,value={'n':self.i})
    def toArray(self):return list(self)
    def one(self):
        result=list(self)
        if len(result)!=1:raise ValueError('expected one')
        return result[0]

class Raw:
    def __init__(self,owner):self.owner=owner
    def __iter__(self):
        for row in self.owner:yield [row['n']]
    def next(self):
        v=self.owner.next()
        if not v.done:v.value=[v.value['n']]
        return v
    def toArray(self):return list(self)

class Sql:
    def __init__(self):self.calls=0;self.cursor=None
    def exec(self,*args):
        self.calls+=1
        if args==('fail',):raise ValueError('sensitive SQL')
        self.cursor=Cursor();return self.cursor

class MeterTests(unittest.TestCase):
    def setUp(self):self.c=Collector(True,'workerd');self.raw=Sql();self.sql=MeterSql(self.raw,self.c)
    def data(self):return self.c.snapshot()['series']['http.exam']
    def test_full_cursor_oracle_no_double_count_raw_interleaving(self):
        with scope(self.c,'http.exam'):
            cursor=self.sql.exec('never-export', 'secret-bind')
            self.assertEqual(cursor.raw().next().value,[1])
            self.assertEqual(cursor.toArray(),[{'n':2},{'n':3}])
        self.assertEqual(self.raw.calls,1);self.assertEqual(self.data()['execAttempts'],1)
        self.assertEqual(self.data()['rowsRead'],self.raw.cursor.rowsRead)
        self.assertEqual(self.data()['rowsWritten'],self.raw.cursor.rowsWritten)
        self.assertEqual(self.data()['partialCursors'],0)
    def test_partial_is_not_consumed_for_measurement(self):
        with scope(self.c,'http.exam'):
            cursor=self.sql.exec('x');cursor.next()
        self.assertEqual(self.raw.cursor.i,1);self.assertEqual(self.data()['rowsRead'],1)
        self.assertEqual(self.data()['partialCursors'],1)
    def test_iteration_and_raw_array_preserve_position(self):
        with scope(self.c,'http.exam'):
            c=self.sql.exec('x');self.assertEqual(list(c.raw()),[[1],[2],[3]])
            self.assertEqual(c.toArray(),[])
        self.assertEqual(self.data()['rowsRead'],3);self.assertEqual(self.data()['rowsWritten'],2)
    def test_error_rows_unknown_and_disabled_identity(self):
        with scope(self.c,'http.exam'):
            with self.assertRaises(ValueError):self.sql.exec('fail')
        self.assertEqual(self.data()['unknownRows'],1);self.assertEqual(self.data()['execErrors'],1)
        self.c.enabled=False;cursor=self.sql.exec('x');self.assertIs(cursor,self.raw.cursor)
    def test_one_failure_remains_partial_and_does_not_change_error(self):
        with scope(self.c,'http.exam'):
            with self.assertRaisesRegex(ValueError,'expected one'):self.sql.exec('x').one()
        self.assertEqual(self.data()['partialCursors'],1);self.assertEqual(self.data()['rowsRead'],3)
        self.assertEqual(self.data()['consumeErrors'],1)
