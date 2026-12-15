import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from backend import cdnc_semantics as semantics
from backend.practice_inventory_cache import get
from backend.transaction_memo import TransactionMemo


class ReadEfficiencyTests(unittest.TestCase):
    def test_one_native_tag_has_bounded_work_even_with_a_large_bank(self):
        db=sqlite3.connect(':memory:')
        db.execute('CREATE TABLE cdnc_question_versions_v1(version_id INTEGER PRIMARY KEY,source_question_id,sub_topic_code,practice_level,raw_json)')
        db.executemany('INSERT INTO cdnc_question_versions_v1 VALUES(?,?,?,?,?)',[(i,'core-'+str(i),'CD08_01','+3',json.dumps({'stem_markdown':'Tam giác có diện tích 20.'}))for i in range(1,4001)])
        steps=[];db.set_progress_handler(lambda:steps.append(1)and 0,100)
        value=semantics.version_tag(db,'version:3999')
        self.assertEqual(value['canonical_key'],'cdnc-core:core-3999')
        self.assertIn('clc-hp',json.loads(value['skills_json']))
        self.assertIsNone(semantics.version_tag(db,'version:5000'))
        self.assertIsNone(semantics.version_tag(db,'school:3999'))
        self.assertLess(len(steps)*100,2000,'One tag must not walk the entire bank')
        db.close()

    def test_committed_inventory_can_be_reused_but_writer_results_never_escape_rollback(self):
        with tempfile.TemporaryDirectory()as tmp:
            path=Path(tmp)/'cache.sqlite3';db=sqlite3.connect(path)
            db.executescript("CREATE TABLE practice_inventory_revision_v1(id INTEGER PRIMARY KEY,identity,generation);INSERT INTO practice_inventory_revision_v1 VALUES(1,'isolated',1);CREATE TABLE public_metadata_snapshots_v1(source_identity,generation,tag,payload_json);CREATE TABLE source(value);INSERT INTO source VALUES('committed');")
            tag=('read-efficiency-test',1)
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            self.assertEqual(get(db,tag,lambda:db.execute('SELECT value FROM source').fetchone()[0]),'committed')
            db.rollback();db.execute('PRAGMA query_only=OFF');db.execute('BEGIN IMMEDIATE')
            self.assertEqual(get(db,tag,lambda:self.fail('Expected committed projection')),'committed')
            db.execute("UPDATE source SET value='uncommitted'");db.execute('UPDATE practice_inventory_revision_v1 SET generation=2')
            self.assertEqual(get(db,tag,lambda:'uncommitted'),'uncommitted')
            db.rollback();db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            self.assertEqual(get(db,tag,lambda:self.fail('Rollback must retain original cache')),'committed')
            db.rollback();db.execute('PRAGMA query_only=OFF');db.execute('BEGIN IMMEDIATE')
            db.execute('UPDATE practice_inventory_revision_v1 SET generation=2')
            self.assertEqual(get(db,tag,lambda:'different committed source'),'different committed source')
            db.rollback();db.close()

    def test_unchanged_learning_evidence_does_not_generate_repeat_writes(self):
        from backend.learning_journey import evidence
        raw=sqlite3.connect(':memory:');raw.row_factory=sqlite3.Row
        raw.executescript('CREATE TABLE learning_skills(id TEXT PRIMARY KEY);INSERT INTO learning_skills VALUES("clc-hp");CREATE TABLE learning_evidence(student_id,source_key,attempt_key,skill_id,earned,maximum,first_attempt,assistance,equivalence_key,finished_at,href,PRIMARY KEY(student_id,attempt_key,source_key,skill_id));')
        db=TransactionMemo(raw)
        args=(db,1,'version:1','main:1',0,1,True,'none','','2026-12-15','/ket-qua-thi/')
        evidence(*args,skills=['clc-hp']);count=raw.total_changes
        evidence(*args,skills=['clc-hp']);self.assertEqual(raw.total_changes,count)
        changed=list(args);changed[4]=1
        evidence(*changed,skills=['clc-hp']);self.assertEqual(raw.total_changes,count+1)
        raw.close()


if __name__=='__main__':unittest.main()
