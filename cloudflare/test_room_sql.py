"""Room SQL uses the tested complete-result facade without duplicate SQL."""
import unittest
from types import SimpleNamespace
from room_sql import RoomSQL

class RoomSQLTests(unittest.TestCase):
    def test_complete_result_preserves_bind_order_and_scalar_types(self):
        calls=[]
        blob=b'\x00\xff'
        def materialize(*args):
            calls.append(args)
            return ['n','v','s'],[[2**62,blob,'🍀'],[None,None,None]]
        def execute(*args):raise AssertionError('Complete SQL must not execute again')
        adapter=RoomSQL(SimpleNamespace(sql=SimpleNamespace(materialize=materialize,exec=execute)))
        rows=adapter.execute('SELECT ?,?',(2,1)).fetchall()
        self.assertEqual(calls,[('SELECT CAST(? AS INTEGER),CAST(? AS INTEGER)','2','1')])
        self.assertEqual(tuple(rows[0]),(2**62,blob,'🍀'));self.assertEqual(tuple(rows[1]),(None,None,None))
    def test_unavailable_before_dispatch_falls_back_exactly_once(self):
        calls=[]
        def execute(*args):
            calls.append(args)
            return SimpleNamespace(columnNames=['v'],raw=lambda:iter([[7]]))
        adapter=RoomSQL(SimpleNamespace(sql=SimpleNamespace(materialize=lambda *_:None,exec=execute)))
        self.assertEqual(adapter.execute('SELECT ?',('synthetic',)).fetchone()[0],7)
        self.assertEqual(calls,[('SELECT ?','synthetic')])
    def test_dispatched_error_keeps_original_exception_and_never_retries(self):
        error=ValueError('synthetic SQL failure');calls=[]
        def materialize(*args):calls.append(args);raise error
        def execute(*args):raise AssertionError('A dispatched failure must not fall back')
        adapter=RoomSQL(SimpleNamespace(sql=SimpleNamespace(materialize=materialize,exec=execute)))
        with self.assertRaises(ValueError)as caught:adapter.execute('UPDATE synthetic SET v=?',(1,))
        self.assertIs(caught.exception,error);self.assertEqual(len(calls),1)
    def test_large_result_continuation_is_consumed_once_without_another_query(self):
        seen=[]
        def rows():
            for n in range(5002):seen.append(n);yield[n]
        adapter=RoomSQL(SimpleNamespace(sql=SimpleNamespace(materialize=lambda *_:(['v'],rows()))))
        result=adapter.execute('SELECT v FROM synthetic').fetchall()
        self.assertEqual(len(result),5002);self.assertEqual(result[-1]['v'],5001);self.assertEqual(seen,list(range(5002)))
    def test_transaction_abort_preserves_domain_error(self):
        error=ValueError('synthetic rollback')
        def transaction(callback):callback()
        adapter=RoomSQL(SimpleNamespace(transactionSync=transaction))
        def change():raise error
        with self.assertRaises(ValueError)as caught:adapter.transaction(change)
        self.assertIs(caught.exception,error)

if __name__=='__main__':unittest.main()
