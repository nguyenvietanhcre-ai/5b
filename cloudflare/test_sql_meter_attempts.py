"""Cloud scalar attempt accounting; native/generic locking and epochs kept."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
import sql_meter as meter
from backend.sql_metrics import Collector,scope
from test_sql_meter import Sql


class AttemptAccounting(unittest.TestCase):
    def test_repeated_cloud_attempts_initialize_once(self):
        c=meter.CloudCollector(True)
        with patch.object(c,'add',wraps=c.add)as initialize:
            for _ in range(100):c.record_exec_attempt('http.family')
            self.assertEqual(initialize.call_count,1)
        self.assertEqual(c.series['http.family']['execAttempts'],100)
        self.assertEqual(c.series['http.family']['rowsWritten'],0)

    def test_disabled_is_noop(self):
        c=meter.CloudCollector(False)
        for _ in range(100):c.record_exec_attempt('http.family')
        self.assertEqual(c.series,{});self.assertEqual(c.dropped,0)

    def test_native_engine_uses_inherited_locked_add_every_time(self):
        c=meter.CloudCollector(True,engine='native')
        with patch.object(c,'add',wraps=c.add)as locked:
            for _ in range(100):c.record_exec_attempt('http.family')
            self.assertEqual(locked.call_count,100)
        self.assertEqual(c.series['http.family']['execAttempts'],100)

    def test_limit_and_unknown_label_keep_bounded_policy(self):
        c=meter.CloudCollector(True,limit=1);c.record_exec_attempt('http.family')
        for _ in range(3):c.record_exec_attempt('synthetic-secret-identity')
        self.assertEqual(set(c.series),{'http.family'});self.assertEqual(c.dropped,3)
        c=meter.CloudCollector(True);c.record_exec_attempt('synthetic-secret-identity')
        self.assertEqual(set(c.series),{'unscoped'})

    def test_cached_method_cannot_keep_previous_epoch_row(self):
        c=meter.CloudCollector(True);sql=meter.MeterSql(Sql(),c);sql.note_exec('http.family')
        old=c.series['http.family'];c.configure(enabled=False,live_cursor=False);sql.note_exec('http.family')
        self.assertEqual(c.series,{})
        c.configure(enabled=True,live_cursor=False);sql.note_exec('http.family')
        self.assertEqual(c.series['http.family']['execAttempts'],1);self.assertEqual(old['execAttempts'],1)
        self.assertIsNot(c.series['http.family'],old)

    def test_telemetry_damage_does_not_raise_or_cache_payload(self):
        c=meter.CloudCollector(True);c.record_exec_attempt('http.family');c.series['http.family']['execAttempts']=None
        c.record_exec_attempt('http.family');self.assertTrue(c.observation_loss)

    def test_generic_collector_still_uses_original_adapter_contract(self):
        c=Collector(True,engine='workerd');sql=meter.MeterSql(Sql(),c)
        with scope(c,'http.exam'):list(sql.exec('synthetic SQL'))
        self.assertEqual(c.series['http.exam']['execAttempts'],1)

    def test_fast_and_locked_logical_counts_match_all_fixed_labels(self):
        fast=meter.CloudCollector(True);locked=Collector(True,engine='workerd')
        for label in sorted(meter.LABELS):
            for _ in range(7):fast.record_exec_attempt(label);locked.add(label,execAttempts=1)
        self.assertEqual(fast.series,locked.series)


if __name__=='__main__':unittest.main()
