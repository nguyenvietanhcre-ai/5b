"""Cloud metadata/fail-open and JS facade contracts, no private inputs."""
import json,shutil,subprocess,sys,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
from backend.sql_metrics import scope
from sql_meter import CloudCollector,MeterSql
from test_sql_meter import Sql

class LiveTests(unittest.TestCase):
    def test_javascript_facade_contracts(self):
        node=shutil.which('node')
        self.assertIsNotNone(node,'Node is required for cursor contract QA')
        result=subprocess.run([node,str(Path(__file__).with_name('test_cursor_stats.mjs'))],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertTrue(json.loads(result.stdout)['passed'])

    def test_metrics_disabled_does_not_load_javascript_accessor(self):
        c=CloudCollector();c.configure(enabled=False,live_cursor=True);c.prepare_reader()
        self.assertFalse(c._reader_ready)

    def test_missing_bridge_fails_open_without_reexecuting_sql(self):
        c=CloudCollector();c.configure(enabled=True,live_cursor=True);raw=Sql();sql=MeterSql(raw,c)
        with scope(c,'http.exam'):self.assertEqual(len(sql.exec('fake-secret').toArray()),3)
        self.assertEqual(raw.calls,1)
        self.assertTrue(c.snapshot()['observationLoss'])
        self.assertEqual(c.snapshot()['rowAccounting'],'lower-bound')
        self.assertNotIn('fake-secret',json.dumps(c.snapshot()))

    def test_legacy_is_explicitly_unreliable_and_disabled_preserves_identity(self):
        c=CloudCollector(True);raw=Sql();sql=MeterSql(raw,c)
        with scope(c,'http.exam'):sql.exec('x').toArray()
        self.assertEqual(c.snapshot()['rowAccounting'],'unreliable')
        c.configure(enabled=False,live_cursor=True)
        self.assertIs(sql.exec('x'),raw.cursor)

    def test_js_scalar_ledger_merge_reset_and_no_payload(self):
        c=CloudCollector();c.configure(enabled=True,live_cursor=True)
        data={'loss':False,'dropped':0,'series':{'http.exam':{'rowsRead':17,'rowsWritten':2,'unknownRows':0,'partialCursors':0,'consumeErrors':0}}}
        def reset(epoch):data['series']={}
        c.ledger=SimpleNamespace(snapshot=lambda:data,reset=reset)
        c.add('http.exam',execAttempts=1)
        with patch.dict(sys.modules,{'workers':SimpleNamespace(python_from_rpc=lambda value:value)}):
            first=c.snapshot();second=c.snapshot()
            self.assertEqual(first,second)
            self.assertEqual(first['series']['http.exam']['rowsRead'],17)
            self.assertEqual(first['rowAccounting'],'observed-complete')
            data['loss']=True
            self.assertEqual(c.snapshot()['rowAccounting'],'lower-bound')
            generation=c.epoch;c.configure(enabled=True,live_cursor=False)
            self.assertGreater(c.epoch,generation)
            self.assertEqual(c.snapshot()['series'],{})
            self.assertLessEqual(len(json.dumps(c.snapshot()).encode()),65536)

    def test_late_legacy_cursor_cannot_change_reset_window(self):
        c=CloudCollector(True);sql=MeterSql(Sql(),c)
        with scope(c,'http.exam'):old=sql.exec('x');old.next()
        c.configure(enabled=False,live_cursor=False);c.configure(enabled=True,live_cursor=False)
        before=c.snapshot();old.toArray();self.assertEqual(c.snapshot(),before)

    def test_aggregate_overflow_exports_safe_lower_bound_and_loss(self):
        c=CloudCollector();c.configure(enabled=True,live_cursor=True)
        data={'loss':False,'dropped':0,'series':{'http.exam':{'rowsRead':float(2**53+1),
              'rowsWritten':0,'unknownRows':0,'partialCursors':0,'consumeErrors':0}}}
        c.ledger=SimpleNamespace(snapshot=lambda:data,reset=lambda epoch:None)
        c.add('http.exam',execAttempts=2**53+1)
        with patch.dict(sys.modules,{'workers':SimpleNamespace(python_from_rpc=lambda value:value)}):result=c.snapshot()
        self.assertEqual(result['series']['http.exam']['rowsRead'],2**53-1)
        self.assertEqual(result['series']['http.exam']['execAttempts'],2**53-1)
        self.assertEqual(result['rowAccounting'],'lower-bound')
        self.assertTrue(result['observationLoss'])

if __name__=='__main__':unittest.main()
