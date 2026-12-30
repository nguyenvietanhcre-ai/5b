import sys,copy,json,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import test_cdnc_intake as fixtures
try:from backend import cdnc_review
except ImportError:import cdnc_review
from backend import cdnc_bank as bank,cdnc_intake as intake,cdnc_variants

class ReviewRevisionTests(unittest.TestCase):
 prepared=fixtures.CDNCIntakeTests.prepared
 def setUp(self):
  fixtures.CDNCIntakeTests.setUp(self)
  for batch in ['synthetic-original','synthetic-review']:
   self.db.execute("INSERT INTO cdnc_bank_batches_v1 VALUES(?,?,'user_authorized_import','pending','{}','2026-12-28')",(batch,bank.sha(batch)))
  self.db.commit()
 def test_repair_adds_new_pin_and_keeps_original_draft_verbatim(self):
  q,p,a=self.prepared(active=False)
  with self.db:old=intake.append_prepared(self.db,q,p,a,'synthetic-original')
  before=tuple(self.db.execute('SELECT * FROM question_versions WHERE id=?',(old['versionId'],)).fetchone())
  q,p,a=self.prepared();p['sourceIndexMetadata']['draft_review_authorization']='user_20261228_process_all_drafts'
  with self.db:new=cdnc_review.append_revision(self.db,q,p,a,'synthetic-review')
  with self.db:again=cdnc_review.append_revision(self.db,q,p,a,'synthetic-review')
  self.assertTrue(new['inserted']);self.assertFalse(again['inserted']);self.assertEqual(new['versionId'],again['versionId'])
  self.assertEqual(new['lessonRevision'],2);self.assertTrue(bank.info(self.db,new['versionId'])['validPin']);self.assertEqual(len(bank.candidate_ids(self.db,5)),1)
  self.assertEqual(before,tuple(self.db.execute('SELECT * FROM question_versions WHERE id=?',(old['versionId'],)).fetchone()))
 def test_topic_mapping_preserves_original_parent_and_defaults(self):
  q,p,a=self.prepared(1,active=False);q['sub_topic_code']='draft-g1-historical';p['rawQuestion']=copy.deepcopy(q)
  with self.db:old=intake.append_prepared(self.db,q,p,a,'synthetic-original')
  parent=tuple(self.db.execute('SELECT q.* FROM questions q JOIN question_versions v ON v.question_id=q.id WHERE v.id=?',(old['versionId'],)).fetchone())
  with self.db:self.db.execute("INSERT INTO topics(grade_id,title,theory_json,client_key)VALUES(1,'Cấu tạo số','[]','L1_CD01_D01')")
  q,p,a=self.prepared(1);p['sourceIndexMetadata']['draft_review_authorization']='user_20261228_process_all_drafts'
  with self.db:new=cdnc_review.append_revision(self.db,q,p,a,'synthetic-review')
  self.assertEqual(parent,tuple(self.db.execute('SELECT * FROM questions WHERE id=?',(parent[0],)).fetchone()))
  self.assertEqual(bank.candidate_metadata(self.db,1)[0]['topicKey'],'L1_CD01_D01');self.assertEqual(cdnc_variants.default_ids(self.db),{})
 def test_usable_source_and_missing_authorization_cannot_be_rewritten(self):
  q,p,a=self.prepared()
  with self.db:intake.append_prepared(self.db,q,p,a,'synthetic-original')
  with self.assertRaises(ValueError):cdnc_review.append_revision(self.db,q,p,a,'synthetic-review')
  p['sourceIndexMetadata']['draft_review_authorization']='user_20261228_process_all_drafts'
  with self.assertRaises(ValueError):cdnc_review.append_revision(self.db,q,p,a,'synthetic-review')
 def test_repeated_same_role_image_reference_is_safe(self):
  q,p,a=self.prepared(active=False)
  with self.db:intake.append_prepared(self.db,q,p,a,'synthetic-original')
  q,p,a=self.prepared();p['sourceIndexMetadata']['draft_review_authorization']='user_20261228_process_all_drafts'
  raw=b'synthetic-image-bytes';h=bank.sha(raw);p['assetRefs']=[{'sha256':h,'role':'solution','alt':'one'},{'sha256':h,'role':'solution','alt':'two'}]
  with self.db:row=cdnc_review.append_revision(self.db,q,p,{h:{'mime':'image/png','payload':raw}},'synthetic-review')
  self.assertEqual(self.db.execute('SELECT count(*)FROM cdnc_question_assets_v1 WHERE version_id=?',(row['versionId'],)).fetchone()[0],1)
 def test_legacy_source_hash_mismatch_cannot_be_promoted(self):
  q,p,a=self.prepared(active=False);original=copy.deepcopy(q)
  with self.db:intake.append_prepared(self.db,q,p,a,'synthetic-original')
  q,p,a=self.prepared();p['sourceIndexMetadata'].update(draft_review_authorization='user_20261228_process_all_drafts',reviewed_source_raw_sha256='0'*64)
  with self.assertRaises(ValueError):cdnc_review.append_revision(self.db,q,p,a,'synthetic-review')
  p['sourceIndexMetadata']['reviewed_source_raw_sha256']=bank.sha(original)
  with self.db:row=cdnc_review.append_revision(self.db,q,p,a,'synthetic-review')
  self.assertTrue(row['inserted'])
