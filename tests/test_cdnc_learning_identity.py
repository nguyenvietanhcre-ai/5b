"""Stable source IDs prevent repeats without excluding teaching-method families."""
import json,sqlite3,unittest
from backend.learning_identity import fresh_versions,native_keys

class CDNCIdentityTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE question_versions(id INTEGER PRIMARY KEY,question_id INTEGER,prompt_json TEXT,grading_rule_json TEXT);CREATE TABLE cdnc_question_versions_v1(version_id INTEGER,source_question_id TEXT,family_id TEXT,sub_topic_code TEXT);CREATE TABLE exam_attempts(id INTEGER,exam_id INTEGER,student_id INTEGER);CREATE TABLE exam_items(exam_id INTEGER,question_version_id INTEGER);')
        for vid,qid,prompt,source in [(1,101,'Branch A prompt','source-A'),(2,102,'Branch B prompt','source-B'),(3,101,'Branch A revised prompt','source-A'),(4,104,'Branch A prompt','source-duplicate-prompt'),(7,199,'Migrated source A prompt','source-A')]:
            self.db.execute('INSERT INTO question_versions VALUES(?,?,?,?)',(vid,qid,json.dumps([{'type':'text','text':prompt}]),'{}'))
            self.db.execute('INSERT INTO cdnc_question_versions_v1 VALUES(?,?,?,?)',(vid,source,'shared-method-family','CD04_02'))
    def seen(self,vid):
        self.db.execute('INSERT INTO exam_attempts VALUES(1,10,7)');self.db.execute('INSERT INTO exam_items VALUES(10,?)',(vid,))
    def test_two_distinct_active_source_branches_in_same_family_are_selectable(self):
        self.assertEqual(fresh_versions(self.db,7,[1,2]),[1,2])
        self.assertNotEqual(native_keys(self.db,[1])[1],native_keys(self.db,[2])[2])
        self.assertEqual(self.db.execute('SELECT count(DISTINCT family_id)FROM cdnc_question_versions_v1').fetchone()[0],1)
    def test_seen_one_branch_excludes_its_revision_and_keeps_other_branch(self):
        self.seen(1)
        self.assertEqual(native_keys(self.db,[1,3])[1],native_keys(self.db,[1,3])[3])
        self.assertEqual(fresh_versions(self.db,7,[3,2]),[2])
    def test_source_identity_survives_a_different_question_row(self):
        self.seen(1)
        self.assertEqual(fresh_versions(self.db,7,[7,2]),[2])
    def test_exact_prompt_and_legacy_math_identity_dedup_are_preserved(self):
        self.assertEqual(fresh_versions(self.db,8,[1,4,2]),[1,2])
        rule=json.dumps({'mathIdentity':{'operation':'same-legacy-core'}})
        for vid,prompt in [(5,'Legacy first wording'),(6,'Legacy second wording')]:
            self.db.execute('INSERT INTO question_versions VALUES(?,?,?,?)',(vid,100+vid,json.dumps([{'type':'text','text':prompt}]),rule))
        self.assertEqual(fresh_versions(self.db,8,[5,6]),[5])

if __name__=='__main__':unittest.main()
