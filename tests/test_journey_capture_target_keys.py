"""F18: capture must seek affected keys while preserving every existing row.

Synthetic databases only. VM-step bounds detect unrelated work/build scans;
actual Workerd rowsRead is measured separately by the runtime regression.
"""
import collections
import re
import sqlite3
import unittest
from pathlib import Path
from backend.database import BACKEND, execute_sql
import test_journey_dirty_conflicts as fixture

MIGRATION='0104_journey_capture_target_keys.sql'

def statements(sql):
    value=''
    for line in sql.splitlines(keepends=True):
        value+=line
        if sqlite3.complete_statement(value):
            yield value;value=''
    if value.strip():raise ValueError('Incomplete fixture SQL')

class JourneyCaptureTargetKeyTests(unittest.TestCase):
    setUpClass=classmethod(fixture.JourneyDirtyConflictTests.setUpClass.__func__)
    tearDownClass=classmethod(fixture.JourneyDirtyConflictTests.tearDownClass.__func__)
    def setUp(self):
        fixture.JourneyDirtyConflictTests.setUp(self)
        self.migration=(BACKEND/'migrations'/MIGRATION).read_text(encoding='utf-8')
        self.names=re.findall(r'DROP TRIGGER (\w+);',self.migration)
        self.original={}
        for sql in statements((BACKEND/'migrations/0103_journey_projection_v3.sql').read_text(encoding='utf-8')):
            name=re.search(r'CREATE TRIGGER (\w+)',sql)
            if name and name[1] in self.names:self.original[name[1]]=sql
        self.assertEqual(len(self.names),73)
    def old(self,db):
        for name,sql in self.original.items():
            db.execute('DROP TRIGGER '+name);db.execute(sql)
    def snapshot(self,db):
        return {name:collections.Counter(map(repr,db.execute('SELECT *FROM "'+name+'"'))) for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'AND name NOT LIKE 'sqlite_%'")}
    def schema(self,db):return {(typ,name):sql for typ,name,sql in db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
    def test_upgrade_preserves_all_source_derived_ledger_and_schema_except_named_triggers(self):
        self.db.execute('UPDATE journey_control_v3 SET capture_enabled=1,enabled=1,processing_enabled=1')
        fixture.JourneyDirtyConflictTests.proof(self)
        self.old(self.db);self.db.commit();before=self.snapshot(self.db);schema=self.schema(self.db)
        self.db.execute('BEGIN');execute_sql(self.db,self.migration);self.db.commit()
        self.assertEqual(self.snapshot(self.db),before)
        after=self.schema(self.db);self.assertEqual(set(after),set(schema))
        self.assertEqual({name for typ,name in schema if schema[(typ,name)]!=after[(typ,name)]},set(self.names))
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        self.assertFalse(list(self.db.execute('PRAGMA foreign_key_check')))
    def test_partial_migration_and_source_mutation_rollback_atomically(self):
        self.old(self.db);self.db.commit();before=self.snapshot(self.db);schema=self.schema(self.db)
        self.db.execute('BEGIN')
        for sql in list(statements(self.migration))[:19]:self.db.execute(sql)
        self.db.rollback();self.assertEqual(self.snapshot(self.db),before);self.assertEqual(self.schema(self.db),schema)
        execute_sql(self.db,self.migration);self.db.execute('UPDATE journey_control_v3 SET capture_enabled=1')
        fixture.JourneyDirtyConflictTests.proof(self);self.db.commit();before=self.snapshot(self.db)
        self.db.execute('BEGIN');self.db.execute('UPDATE learning_evidence SET earned=0');self.db.rollback()
        self.assertEqual(self.snapshot(self.db),before)
    def test_target_updates_search_owner_and_composite_key_in_all_replaced_triggers(self):
        checked=0
        for name,sql in self.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'"):
            if name not in self.names:continue
            self.assertIn('(SELECT capture_enabled FROM journey_control_v3 WHERE id=1)=1',sql.split(' BEGIN',1)[0],name)
            for statement in re.findall(r'UPDATE journey_(?:build|work)_v3 SET [^;]+;',sql):
                table=re.search(r'UPDATE (\w+)',statement)[1]
                query=re.sub(r'\b(?:OLD|NEW)\.\w+','1',statement)
                plan=[r[3] for r in self.db.execute('EXPLAIN QUERY PLAN '+query)]
                self.assertTrue(any(x.startswith('SEARCH '+table+' ') for x in plan),(name,plan))
                self.assertFalse(any(x.startswith('SCAN '+table) for x in plan),(name,plan));checked+=1
        # 164 replacements plus eight already indexed UPDATEs in those bodies.
        self.assertEqual(checked,172)
    def test_source_vm_work_does_not_grow_with_unrelated_work_or_builds(self):
        self.db.execute('UPDATE journey_control_v3 SET capture_enabled=0')
        self.db.execute("INSERT INTO learning_assistance(student_id,attempt_key,source_key,kind,created_at)VALUES(1,'main:7','qa','visual','2026-12-20')")
        for sid in (1,2):self.db.execute('INSERT INTO journey_build_v3(student_id)SELECT ? WHERE NOT EXISTS(SELECT 1 FROM journey_build_v3 WHERE student_id=?)',(sid,sid))
        self.db.execute("INSERT INTO journey_work_v3 VALUES(1,'main','7',1,0,1)")
        def measure():
            ticks=[0]
            def tick():ticks[0]+=1;return 0
            self.db.set_progress_handler(tick,10)
            try:
                for _ in range(10):self.db.execute("UPDATE learning_assistance SET kind=CASE kind WHEN 'visual'THEN 'hint'ELSE 'visual'END WHERE student_id=1 AND attempt_key='main:7'")
            finally:self.db.set_progress_handler(None,0)
            return ticks[0]
        for capture in (0,1):
            self.db.execute('UPDATE journey_control_v3 SET capture_enabled=?',(capture,))
            baseline=measure()
            for count in (10,50,200,1000,5000):
                self.db.execute('UPDATE journey_control_v3 SET capture_enabled=0')
                self.db.execute('DELETE FROM journey_work_v3 WHERE student_id=2')
                self.db.executemany("INSERT INTO journey_work_v3 VALUES(2,'event',?,1,1,1)",[(str(i),)for i in range(count)])
                self.db.execute('DELETE FROM journey_build_v3 WHERE student_id>2')
                self.db.executemany('INSERT INTO journey_build_v3(student_id)VALUES(?)',[(i+3,)for i in range(count)])
                self.db.execute('UPDATE journey_control_v3 SET capture_enabled=?',(capture,))
                with self.subTest(capture=capture,count=count):self.assertLessEqual(measure(),baseline+20)
            self.db.execute('DELETE FROM journey_work_v3 WHERE student_id=2');self.db.execute('DELETE FROM journey_build_v3 WHERE student_id>2')
    def test_old_new_owner_outer_upsert_conflicts_noop_and_delete_match_baseline(self):
        baseline=sqlite3.connect(':memory:');self.addCleanup(baseline.close);self.db.backup(baseline);self.old(baseline)
        for db in (baseline,self.db):db.execute('UPDATE journey_control_v3 SET capture_enabled=1,enabled=1,processing_enabled=1')
        actions=[
            "INSERT INTO learning_assistance(student_id,attempt_key,source_key,kind,created_at)VALUES(1,'main:7','qa','visual','2026-12-20')",
            "INSERT INTO learning_assistance(student_id,attempt_key,source_key,kind,created_at)VALUES(1,'main:7','qa','visual','2026-12-21')ON CONFLICT(student_id,attempt_key,source_key,kind)DO UPDATE SET created_at=excluded.created_at",
            "UPDATE OR ABORT learning_assistance SET student_id=2,attempt_key='school:8'",
            "UPDATE learning_assistance SET kind=kind",
            "UPDATE OR IGNORE learning_assistance SET attempt_key='unsupported:9'",
            'DELETE FROM learning_assistance',
        ]
        for action in actions:
            with self.subTest(action=action):
                baseline.execute(action);self.db.execute(action)
                self.assertEqual(self.snapshot(self.db),self.snapshot(baseline))

if __name__=='__main__':unittest.main()
