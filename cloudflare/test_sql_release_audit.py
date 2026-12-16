import hashlib,json,unittest
from unittest.mock import patch
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase
import release_audit as audit

class SQLReleaseAuditTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.addCleanup(self.storage.db.close);self.database=StorageDatabase(self.storage);self.key='a'*40
  self.storage.db.executescript("CREATE TABLE accounts(id INTEGER PRIMARY KEY,value TEXT);INSERT INTO accounts VALUES(1,'retained');CREATE TABLE schema_migrations(name TEXT PRIMARY KEY);INSERT INTO schema_migrations VALUES('before');CREATE TABLE public_metadata_snapshots_v1(tag TEXT,payload TEXT);INSERT INTO public_metadata_snapshots_v1 VALUES('old','cache');")
  for name in audit.RETIRED_EMPTY:self.storage.db.execute('CREATE TABLE '+name+'(value TEXT)')
  self.storage.db.executescript("CREATE TABLE practice_inventory_revision_v1(id INTEGER PRIMARY KEY,identity TEXT,generation INTEGER);INSERT INTO practice_inventory_revision_v1 VALUES(1,'same-source',10);")
 def begin(self):
  with patch('transfer.bookmark',return_value='local-test-bookmark'):return audit.begin(self.database,self.key)
 def test_digest_chunks_allow_only_empty_retirement_and_derived_cache_refresh(self):
  self.begin()
  for name in audit.RETIRED_EMPTY:self.storage.db.execute('DROP TABLE '+name)
  self.storage.db.executescript("ALTER TABLE accounts ADD COLUMN public_mark TEXT DEFAULT '{}';DELETE FROM public_metadata_snapshots_v1;INSERT INTO public_metadata_snapshots_v1 VALUES('new','cache');INSERT INTO schema_migrations VALUES('after');UPDATE practice_inventory_revision_v1 SET generation=generation+1;CREATE TABLE cloudflare_arena_rooms(value TEXT);")
  report=audit.finalize(self.database,self.key,exact_business=True)
  self.assertEqual(report['status'],'passed');self.assertEqual(set(report['retiredProvenEmptyTables']),audit.RETIRED_EMPTY);self.assertTrue(audit.is_open(self.database,self.key))
  header=json.loads(audit.get(self.database,self.key)['baseline_json']);self.assertEqual(header['format'],'5bmath-row-audit-v2');self.assertNotIn('rows',header['tables']['accounts']);self.assertFalse(report['accountRowsDownloaded'])
 def test_changed_or_added_business_rows_remain_closed(self):
  self.begin();self.storage.db.execute("UPDATE accounts SET value='changed'")
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
  self.storage.db.execute("UPDATE accounts SET value='retained'");self.storage.db.execute("INSERT INTO accounts VALUES(2,'extra')")
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed');self.assertFalse(audit.is_open(self.database,self.key))
 def test_new_derived_evidence_can_be_added_but_old_evidence_cannot_be_changed_or_removed(self):
  self.storage.db.executescript("CREATE TABLE learning_evidence(id,score);INSERT INTO learning_evidence VALUES('existing',1);")
  self.begin();self.storage.db.execute("INSERT INTO learning_evidence VALUES('new-proof',0)")
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'passed')
  self.storage.db.execute("UPDATE learning_evidence SET score=0 WHERE id='existing'")
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
  self.storage.db.execute("DELETE FROM learning_evidence WHERE id='existing'")
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
 def test_nonempty_retirement_is_rejected_and_chunked_baseline_is_idempotent(self):
  self.storage.db.execute("INSERT INTO source_papers VALUES('keep')");self.begin();self.storage.db.execute('DROP TABLE source_papers')
  self.assertEqual(audit.compare(self.database,self.key)['status'],'failed');self.assertEqual(self.begin()['status'],'already-recorded')
 def test_large_table_is_chunked_and_unexpected_new_table_is_rejected(self):
  self.storage.db.executemany('INSERT INTO accounts VALUES(?,?)',[(n,'QA-'+str(n))for n in range(2,4003)])
  self.begin();header=json.loads(audit.get(self.database,self.key)['baseline_json'])
  self.assertEqual(len(header['tables']['accounts']['chunks']),2)
  self.assertLess(len(audit.get(self.database,self.key)['baseline_json']),100000)
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'passed')
  self.storage.db.execute('CREATE TABLE unexpected_grants(value TEXT)')
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
 def test_source_identity_and_existing_room_rows_are_never_excluded(self):
  self.storage.db.execute('CREATE TABLE cloudflare_arena_rooms(value TEXT)');self.storage.db.execute("INSERT INTO cloudflare_arena_rooms VALUES('active-room')");self.begin()
  self.storage.db.execute("UPDATE practice_inventory_revision_v1 SET identity='different'")
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
  self.storage.db.execute("UPDATE practice_inventory_revision_v1 SET identity='same-source'");self.storage.db.execute('DELETE FROM cloudflare_arena_rooms')
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
 def test_bounded_source_proof_handles_one_megabyte_blobs_and_resumes_without_downloading_them(self):
  import clean_release
  self.storage.db.execute('CREATE TABLE school_source_chunks(name TEXT,part INTEGER,data BLOB,sha256 TEXT,PRIMARY KEY(name,part))WITHOUT ROWID')
  contents=[b'Q'*1048576,b'1',b'2',b'3',b'4'];parts=[]
  for i,data in enumerate(contents):
   sha=hashlib.sha256(data).hexdigest();parts.append({'bytes':len(data),'sha256':sha})
   self.storage.db.execute('INSERT INTO school_source_chunks VALUES(?,?,?,?)',('qa',i,data,sha))
  manifest={'chunks':5,'sourceSha256':'sealed-qa','files':{'qa':{'parts':parts}}}
  with patch.object(clean_release,'MANIFEST',manifest):
   self.begin();header=json.loads(audit.get(self.database,self.key)['baseline_json'])
   self.assertEqual(header['tables']['school_source_chunks']['encoding'],'sealed-source-size-v1')
   self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
   first=audit.verify_source_batch(self.database,self.key);self.assertFalse(first['complete']);self.assertEqual(first['verifiedChunks'],4)
   self.database=StorageDatabase(self.storage)
   self.storage.db.execute("UPDATE school_source_chunks SET data=x'35'WHERE part=4")
   with self.assertRaises(audit.APIError):audit.verify_source_batch(self.database,self.key)
   self.assertFalse(audit.source_proof_complete(self.database,self.key))
   self.storage.db.execute('UPDATE school_source_chunks SET data=?WHERE part=4',(contents[4],))
   last=audit.verify_source_batch(self.database,self.key);self.assertTrue(last['complete']);self.assertFalse(last['sourceBytesDownloaded'])
   self.assertEqual(audit.finalize(self.database,self.key,exact_business=True)['status'],'passed')
   self.assertFalse(any('hex("data")'in sql for sql in self.storage.writes))
 def test_keyset_audit_keeps_composite_integer_keys_and_full_int64_rowids(self):
  self.storage.db.execute('CREATE TABLE keyed(name TEXT,part INTEGER,value TEXT,PRIMARY KEY(name,part))WITHOUT ROWID')
  self.storage.db.executemany('INSERT INTO keyed VALUES(?,?,?)',[('qa',i,str(i))for i in range(35)])
  self.storage.db.execute("INSERT INTO accounts VALUES(9223372036854775807,'large-key')")
  self.begin();report=audit.compare(self.database,self.key,exact_business=True)
  self.assertEqual(report['status'],'passed')
  self.storage.db.execute("UPDATE keyed SET value='changed'WHERE part=31")
  self.assertEqual(audit.compare(self.database,self.key,exact_business=True)['status'],'failed')
