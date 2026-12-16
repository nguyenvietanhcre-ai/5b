import json,sqlite3,tempfile,unittest
from pathlib import Path
from backend.database import initialize
from backend import platform_api as api,public_metadata as meta
from backend.question_access import allowed
from backend.question_source_batch import SourceBatch
from backend.read_memo import ReadMemo

class QuestionSourceBatchTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'source.sqlite3';initialize(self.path);api.seed_catalog(self.path)
 def legacy(self,db,grade):
  session={'student_id':-1,'account_id':-1};native={r[0]for r in db.execute('SELECT version_id FROM cdnc_question_versions_v1')};rows=[]
  for vid,qid,revision,level in db.execute("SELECT v.id,q.id,v.revision,v.difficulty FROM questions q JOIN question_versions v ON v.question_id=q.id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=? AND v.status='published' AND v.difficulty IN(1,2,3,4) AND v.curriculum_week<=35 AND t.client_key IS NOT NULL ORDER BY q.id,v.revision",(grade,)):
   roles=[role for role in ('Free','VIP','VIP+')if allowed(db,vid,session=session,purpose='practice',projected_tier=role)]
   if roles:rows.append([vid,qid,revision,level,roles,vid in native and 'VIP+'in roles])
  return rows
 def test_public_legacy_inventory_exact_parity_for_all_grades_and_withdrawal(self):
  for phase in range(2):
   if phase:
    with api.connect(self.path,True)as db:
     vid=db.execute('SELECT id FROM question_versions LIMIT 1').fetchone()[0]
     db.execute("INSERT INTO students(student_code,full_name,grade_level)VALUES('qa-source','QA',5)")
     sid=db.execute('SELECT id FROM students').fetchone()[0]
     report=db.execute("INSERT INTO question_reports_v1(student_id,provider,attempt_key,position,source_kind,source_key,question_json,reason,created_at)VALUES(?,'main','qa',1,'native',?,'{}','QA',?)",(sid,str(vid),api.stamp())).lastrowid
     db.execute("INSERT INTO question_withdrawals_v1 VALUES('native',?,?,?)",(str(vid),report,api.stamp()))
   with api.connect(self.path)as db:
    db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
    for grade in range(1,6):
     self.assertEqual(meta.legacy_stock(ReadMemo(db),grade),self.legacy(ReadMemo(db),grade))
 def test_all_point_source_rows_match_existing_cursors_and_remain_transaction_local(self):
  with api.connect(self.path)as db:
   from backend.mcq_import import TABLES
   for statement in TABLES:db.execute(statement)
   vid=db.execute('SELECT id FROM question_versions LIMIT 1').fetchone()[0]
   db.execute('INSERT INTO mcq_versions VALUES(?,?,?,?,?,?,?,?,?)',(vid,'qa-cursor',1,'qa','qa',1,'qa','qa','{"inputGuide":{"instruction":"QA","labels":[],"units":[],"separator":";"}}'))
   db.commit()
   db.execute('BEGIN');ids=[r[0]for r in db.execute('SELECT id FROM question_versions')];batch=SourceBatch(db,ids)
   from backend.question_source_batch import SPECS
   for sql,(_,kind)in SPECS.items():
    values=ids if kind=='versions'else list(map(str,ids))if kind=='native'else list(batch.cores)
    for key in values[:12]:
     original=db.execute(sql,(key,));expected=[tuple(r)for r in original];actual=[tuple(r)[:-1]for r in batch.execute(sql,(key,))]
     self.assertEqual(actual,expected,sql)
