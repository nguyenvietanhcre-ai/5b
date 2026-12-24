"""School read parity, source integrity and snapshot ownership on fake data."""
import copy,json,os,sqlite3,unittest
from unittest.mock import patch
from backend import platform_api as api,cdnc_bank as bank,school_exams as school,school_read as read,practice_review as review
from sql_school_fixture import make


class SchoolReadTests(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{'MAM_TOAN_SCHOOL_READ_V1':'1'});self.flags.start();self.addCleanup(self.flags.stop)
        # All IDs in this fixture are generated QA questions. None belong to
        # the private official-paper policy; exercise the real Free mapper
        # with its correct empty lookup instead of requiring private files.
        self.manifest=patch('backend.school_catalogue.learning_manifest',return_value={'questions':{}});self.manifest.start();self.addCleanup(self.manifest.stop)
        self.f,self.key,self.sid=make(3,asset_bytes=32);self.addCleanup(self.f.doCleanups)
    def row(self,db):return school.owned(db,self.sid,self.key)
    def submit(self,answers=None):
        with self.f.db:
            if answers is not None:self.f.db.execute('UPDATE school_exam_attempts SET answers=? WHERE id=?',(api.packed(answers),self.key))
            self.f.db.execute('UPDATE school_exam_attempts SET submitted_at=? WHERE id=?',(api.stamp(),self.key))
    def compare(self):
        with api.connect(self.f.path,False)as db:
            row=self.row(db)
            with patch.dict(os.environ,{'MAM_TOAN_SCHOOL_READ_V1':'0'}):old=school.visible(row,db)
            self.assertEqual(school.visible(row,db),old)
            self.assertEqual(review.school_summary(db,row),review.school_score(old))
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],0)
            return old
    def test_full_draft_submitted_correct_wrong_empty(self):
        draft=self.compare()
        self.assertNotIn('nativeLesson',draft['questions'][0])
        self.submit([api.packed({'G1_I1':answer})for answer in('180000','1','')]);self.compare()
    def test_numeric_string_ids_keep_full_dto(self):
        self.f.doCleanups();self.f,self.key,self.sid=make(3,asset_bytes=32,string_ids=True);self.addCleanup(self.f.doCleanups)
        self.compare();self.submit();self.compare()
    def test_score_only_never_encodes_data_urls(self):
        self.submit()
        with api.connect(self.f.path,False)as db,patch.object(read.base64,'b64encode',side_effect=AssertionError('summary encoded image')):
            self.assertEqual(review.school_summary(db,self.row(db)),10)
    def test_score_only_still_rejects_corrupt_asset(self):
        self.submit()
        with self.f.db:self.f.db.execute("UPDATE local_lesson_assets SET payload=X'000102'")
        for flag in('0','1'):
            for score in(False,True):
                with self.subTest(flag=flag,score=score),patch.dict(os.environ,{'MAM_TOAN_SCHOOL_READ_V1':flag}),api.connect(self.f.path,False)as db:
                    with self.assertRaises(api.APIError)as err:review.school_summary(db,self.row(db))if score else school.visible(self.row(db),db)
                    self.assertEqual(err.exception.status,503);self.assertFalse(db.in_transaction)
    def test_missing_asset_link_keeps_failure(self):
        self.submit()
        # Simulate damaged storage on a synthetic DB, restoring all immutable
        # triggers before rendering. Production schemas are never mounted.
        with self.f.db:
            triggers=self.f.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'AND tbl_name='cdnc_question_assets_v1'").fetchall()
            for name,_ in triggers:self.f.db.execute('DROP TRIGGER "'+name.replace('"','""')+'"')
            self.f.db.execute('DELETE FROM cdnc_question_assets_v1 WHERE version_id=(SELECT max(version_id) FROM cdnc_question_assets_v1)')
            for _,sql in triggers:self.f.db.execute(sql)
        for score in(False,True):
            with self.subTest(score=score),api.connect(self.f.path,False)as db:
                with self.assertRaises(api.APIError):review.school_summary(db,self.row(db))if score else school.visible(self.row(db),db)
                self.assertFalse(db.in_transaction)
    def test_pin_corruption_preserves_full_and_score_error(self):
        self.submit()
        # Broken parent pins follow the original no-info behavior; corrupt
        # only the selected variant so the API's normal 503 is exercised.
        with patch.object(bank,'pin_digest',return_value='corrupt'):self.compare()
    def test_selected_variant_invalid_pin_503(self):
        self.submit();vid=json.loads(self.row(self.f.db)['snapshot'])['questions'][0]['sourceVersionId']
        digest=bank.pin_digest
        def invalid(row):return 'corrupt'if row['id']==vid else digest(row)
        with patch.object(bank,'pin_digest',side_effect=invalid):
            for flag in('0','1'):
                with patch.dict(os.environ,{'MAM_TOAN_SCHOOL_READ_V1':flag}),api.connect(self.f.path,False)as db:
                    with self.assertRaises(api.APIError):review.school_summary(db,self.row(db))
    def test_caller_writer_not_committed_or_rolled_back(self):
        with api.connect(self.f.path,True)as db:
            db.execute("UPDATE students SET full_name='Tên giả chưa commit' WHERE id=?",(self.sid,))
            school.visible(self.row(db),db);self.assertTrue(db.in_transaction)
            with api.connect(self.f.path,False)as other:self.assertNotEqual(other.execute('SELECT full_name FROM students WHERE id=?',(self.sid,)).fetchone()[0],'Tên giả chưa commit')
            db.rollback()
    def test_exception_restores_query_only_and_transaction(self):
        for initial in(0,1):
            with api.connect(self.f.path,False)as db:
                db.execute('PRAGMA query_only='+str(initial))
                with self.assertRaisesRegex(RuntimeError,'injected'),patch.object(bank,'annotate',side_effect=RuntimeError('injected')):school.visible(self.row(db),db)
                self.assertFalse(db.in_transaction);self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],initial)
    def test_unknown_adapter_never_begins_transaction(self):
        class Adapter:
            in_transaction=False
            def execute(self,*args):raise AssertionError('unknown adapter issued SQL')
        with read.RenderScope(Adapter(),[1,2],False)as scope:self.assertIsNone(scope.reader)
    def test_missing_generation_falls_back_without_owned_transaction(self):
        with sqlite3.connect(':memory:')as db:
            with read.RenderScope(db,[1,2],False)as scope:self.assertIsNone(scope.reader)
            self.assertFalse(db.in_transaction);self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],0)
    def test_asset_budget_and_mutable_dto_isolation(self):
        with api.connect(self.f.path,True)as db:
            ids=[q['sourceVersionId']for q in json.loads(self.row(db)['snapshot'])['questions']]
            for limit in(0,1,120,100000):
                with self.subTest(limit=limit),patch.object(read,'MAX_BYTES',limit):
                    source=read.Sources(db,ids,True)
                    first=bank.annotate(db,ids[0],{},True,_source=source)
                    before=copy.deepcopy(first)
                    second=bank.annotate(db,ids[0],{},True,_source=source)
                    second['nativeLesson']['sections'].clear();second['answerFields'].clear();second['pdfLayout']['qaMutation']=True
                    self.assertEqual(first,before)
                    self.assertLessEqual(source.bytes,limit)
                    self.assertTrue(all('qaMutation'not in value.get('pdfLayout',{})for value in source.infos.values()))
    def after_snapshot(self,action):
        exit_scope=read.RenderScope.__exit__
        def close(scope,*args):
            exit_scope(scope,*args)
            if scope.owned:action()
        return patch.object(read.RenderScope,'__exit__',close)
    def test_owner_revocation_after_snapshot_denies(self):
        # Attempt ownership itself is immutable. An inconsistent/stale owned
        # context must still fail its final check without rewriting an owner.
        with api.connect(self.f.path,False)as db:
            row=dict(self.row(db));row['student_id']=self.sid+1
            with self.assertRaises(api.APIError)as err:school.visible(row,db)
            self.assertEqual(err.exception.status,404)
    def test_source_generation_changed_renders_fresh_legacy(self):
        legacy=school._visible_legacy
        def bump():
            with self.f.db:self.f.db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
        with api.connect(self.f.path,False)as db,self.after_snapshot(bump),patch.object(school,'_visible_legacy',wraps=legacy)as calls:
            school.visible(self.row(db),db);self.assertEqual(calls.call_count,2);self.assertNotIn('_source',calls.call_args.kwargs)
    def test_wallet_revocation_after_snapshot_rechecks_policy(self):
        self.submit()
        allowed=[True]
        def revoke():
            allowed[0]=False
        # Debit rows cannot be deleted; model a changed authoritative decision
        # at its policy boundary rather than weaken immutable ledger rules.
        with patch('backend.practice_ai.eligible',side_effect=lambda *a:allowed[0]):
            with api.connect(self.f.path,False)as db,self.after_snapshot(revoke):value=school.visible(self.row(db),db)
            with patch.dict(os.environ,{'MAM_TOAN_SCHOOL_READ_V1':'0'}),api.connect(self.f.path,False)as db:self.assertEqual(value,school.visible(self.row(db),db))
    def test_ai_states_keep_score_contract_without_calls(self):
        self.submit()
        for state in('queued','running','failed','needs_review','done'):
            for verified in(False,True):
                def attach(db,kind,key,result,**kwargs):
                    result['aiAssessment']={'state':state,'weightStatus':'verified'if verified else'unverified','earned':7,'maximum':10}
                    return result
                with self.subTest(state=state,verified=verified),patch('backend.practice_ai.attach',side_effect=attach):
                    self.compare()
    def test_bound_point_batches_preserve_default_and_parameter_limit(self):
        from backend.question_source_batch import SourceBatch
        calls=[]
        class Recorded:
            def __init__(self,db):self.db=db
            def __getattr__(self,key):return getattr(self.db,key)
            def execute(self,sql,args=()):calls.append((sql,len(args)));return self.db.execute(sql,args)
        with api.connect(self.f.path,True)as db:
            ids=[q['sourceVersionId']for q in json.loads(self.row(db)['snapshot'])['questions']]
            selected=ids+list(range(100001,100251));source=SourceBatch(Recorded(db),selected,_max_bind_batch=96)
            self.assertEqual([bank.info(source,vid)for vid in ids],[bank.info(db,vid)for vid in ids])
            self.assertTrue(any(' UNION ALL 'in sql for sql,_ in calls));self.assertLessEqual(max(n for _,n in calls),96)
            for bad in(0,97,True,'96'):
                with self.assertRaises(ValueError):SourceBatch(db,ids,_max_bind_batch=bad)
            calls.clear();SourceBatch(Recorded(db),ids)
            self.assertTrue(any('json_each'in sql for sql,_ in calls));self.assertFalse(any(' UNION ALL 'in sql for sql,_ in calls))
    def test_single_full_source_retains_original_read_path(self):
        self.f.doCleanups();self.f,self.key,self.sid=make(1,asset_bytes=32);self.addCleanup(self.f.doCleanups)
        with api.connect(self.f.path,False)as db,patch.object(read.RenderScope,'__enter__',side_effect=AssertionError('unneeded single-source snapshot')):
            row=self.row(db);self.assertEqual(school.visible(row,db),school._visible_legacy(row,db))
    def test_no_source_full_render_retains_original_read_path(self):
        with api.connect(self.f.path,False)as db,patch.object(read.RenderScope,'__enter__',side_effect=AssertionError('unneeded source-free snapshot')):
            row=dict(self.row(db));paper=json.loads(row['snapshot']);paper['cdncBank']=False;row['snapshot']=api.packed(paper)
            self.assertEqual(school.visible(row,db),school._visible_legacy(row,db))


if __name__=='__main__':unittest.main()
