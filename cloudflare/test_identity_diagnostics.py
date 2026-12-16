import unittest
from unittest.mock import patch
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase
import identity_diagnostics

class IdentityDiagnosticsTests(unittest.TestCase):
 def test_readonly_source_check_returns_only_counts_and_digest(self):
  storage=FakeStorage();self.addCleanup(storage.db.close);database=StorageDatabase(storage)
  storage.db.execute('CREATE TABLE question_versions(id INTEGER PRIMARY KEY,question_id,prompt_json,grading_rule_json)')
  storage.db.executemany("INSERT INTO question_versions VALUES(?,?,'[]','{}')",[(n,n)for n in range(1,212)])
  before=storage.db.total_changes
  with patch.object(identity_diagnostics,'candidate_metadata',return_value=[{'versionId':n}for n in range(1,212)]):result=database.transaction(lambda:identity_diagnostics.check(database))['result']
  self.assertEqual(result['checkedVersions'],211);self.assertEqual(len(result['sha256']),64);self.assertEqual(storage.db.total_changes,before);self.assertFalse(result['accountRowsDownloaded']);self.assertFalse(result['sourceBytesDownloaded'])
