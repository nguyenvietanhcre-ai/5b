"""Progress metadata parity and bounded reads; all accounts/content are fake."""
import importlib.util,json,os,sqlite3,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import learning_insights as insights,progress_reads as batch,platform_api as api
from backend.database import initialize
from backend.transaction_memo import TransactionMemo

STAMP='2026-12-12T08:00:00Z'
SID=20001
_spec=importlib.util.spec_from_file_location('backend._f08_progress_oracle',Path(__file__).with_name('progress_f08_oracle.py'))
ORACLE=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(ORACLE)

def seed(db,n=70,questions=3,*,sid=SID,exam_start=10001,foreign=True):
    db.execute('BEGIN')
    for aid,student in(((10001,sid),(10002,sid+1))if foreign else((10001,sid),)):
        if db.execute('SELECT 1 FROM students WHERE id=?',(student,)).fetchone():continue
        db.execute("INSERT INTO accounts(id,account_code,login_identifier,birth_year,invite_code,created_at)VALUES(?,?,?,2016,?,?)",(aid,'F06-A-'+str(aid),'f06-'+str(aid)+'@example.test','F06-I-'+str(aid),STAMP))
        db.execute("INSERT INTO students(id,account_id,student_code,full_name,grade_level)VALUES(?,?,?,'Fake child',5)",(student,aid,'F06-S-'+str(student)))
    for key in('qa-A','qa-B'):db.execute('INSERT OR IGNORE INTO learning_skills(id,title,grade,updated_at)VALUES(?,?,5,?)',(key,key,STAMP))
    db.execute("INSERT OR IGNORE INTO topics(id,grade_id,title,client_key)VALUES(10001,5,'Fake topic','qa-progress')")
    for i in range(n):
        eid=exam_start+i
        db.execute("INSERT INTO exams(id,exam_code,title,grade_level,duration_minutes,status,owner_student_id,created_at)VALUES(?,?,?,5,30,'published',?,?)",(eid,'F06-E-'+str(eid),'Fake exam '+str(i),sid,STAMP))
        for j in range(questions):
            qid=eid*100+j
            db.execute('INSERT INTO questions(id,grade_id,topic_id,question_code)VALUES(?,5,10001,?)',(qid,'F06-Q-'+str(qid)))
            db.execute("INSERT INTO question_versions(id,question_id,revision,difficulty,prompt_json,grading_rule_json,solution_steps_json,status)VALUES(?,?,1,1,'[]','{}','[]','published')",(qid,qid))
            db.execute('INSERT INTO exam_items(exam_id,position,question_version_id,max_points)VALUES(?,?,?,1)',(eid,j+1,qid))
            db.execute('INSERT INTO learning_question_tags VALUES(?,?,?,?,?,?,?)',('version:'+str(qid),'alias:'+str(qid),'["qa-A","qa-B"]','','1',None,STAMP))
        db.execute("INSERT INTO exam_attempts(id,exam_id,student_id,started_at,due_at,submitted_at,earned_points,total_points,status)VALUES(?,?,?,'2026-12-12T07:00:00Z','2026-12-12T09:00:00Z',?,2,3,'submitted')",(eid,eid,sid,STAMP))
        for kind in('visual','hint'):db.execute('INSERT INTO learning_assistance VALUES(?,?,?,?,?)',(sid,'main:'+str(eid),'version:'+str(eid*100),kind,STAMP))
        if i%3==0 and i>0:db.execute('INSERT INTO study_retakes VALUES(?,?,?,?,?)',(eid,exam_start,eid-1,sid,STAMP))
    db.execute('COMMIT')
    assert not db.execute('PRAGMA foreign_key_check').fetchone()

class ProgressReadBatchTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[1]/'work/progress-test-databases';root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'synthetic.sqlite3';initialize(self.path)
        self.raw=sqlite3.connect(self.path,isolation_level=None);self.raw.row_factory=sqlite3.Row;self.raw.execute('PRAGMA foreign_keys=ON');self.addCleanup(self.raw.close)
        seed(self.raw);self.db=TransactionMemo(self.raw);self.handler=SimpleNamespace(server=SimpleNamespace())
    def read(self,flag='1',**kwargs):
        with patch.dict(os.environ,{'MAM_TOAN_PROGRESS_READ_BATCH_V1':flag}):return insights.progress_entries(self.handler,self.db,SID,**kwargs)
    def equal(self,**kwargs):
        before=self.raw.total_changes;expected=ORACLE.progress_entries(self.handler,self.db,SID,**kwargs)
        self.assertEqual(self.read('0',**kwargs),expected);actual=self.read(**kwargs)
        self.assertEqual(actual,expected);self.assertEqual(before,self.raw.total_changes);return actual
    def test_chunk_order_alias_multi_skill_and_full_progress_fields(self):
        result=self.equal(after='2026-12-06',before='2026-12-13');self.assertEqual(len(result),70)
        self.assertEqual(result[0]['id'],'main:10070');self.assertEqual(result[0]['assistance'],'hint+visual')
        self.assertEqual(result[0]['topicKeys'],['qa-A','qa-B']);self.assertFalse(result[0]['first']);self.assertEqual(result[0]['questionCount'],3)
    def test_main_sql_reduction_and_no_writes(self):
        sql=[];self.raw.set_trace_callback(sql.append)
        self.read('0',after='2026-12-06',before='2026-12-13');old=len(sql);sql.clear()
        self.read(after='2026-12-06',before='2026-12-13');new=len(sql);self.raw.set_trace_callback(None)
        self.assertLessEqual(new,old*.2,(old,new));self.assertFalse(any(q.startswith(('INSERT','UPDATE','DELETE'))for q in sql))
    def test_filtered_owner_window_and_reference(self):
        self.raw.execute('UPDATE exam_attempts SET student_id=? WHERE id=10002',(SID+1,))
        self.raw.execute("UPDATE exam_attempts SET submitted_at='2026-12-01T08:00:00Z' WHERE id=10003")
        result=self.equal(after='2026-12-06',before='2026-12-13');self.assertEqual(len(result),68)
        self.assertEqual(len(self.equal(reference=('main',10001))),1)
        self.assertEqual(self.equal(after='2027-01-01'),[])
    def test_missing_tag_uses_curriculum_fallback_and_missing_skill_title(self):
        self.raw.execute("DELETE FROM learning_question_tags WHERE source_key='version:1000100'")
        self.raw.execute("UPDATE learning_question_tags SET skills_json='[\"missing\",\"qa-B\"]' WHERE source_key='version:1000101'")
        result=self.equal();last=result[-1]
        self.assertEqual(last['topicKeys'],['curriculum:5:qa-progress','qa-A','qa-B'])
    def test_legacy_metadata_cap_fallback_keeps_all_rows(self):
        expected=self.read('0')
        with patch.object(batch,'MAX_ROWS',1):actual=self.read()
        self.assertEqual(actual,expected)
        with patch.object(batch,'MAX_BYTES',1):self.assertEqual(self.read(),expected)
    def test_metadata_write_and_rollback_boundary_invalidate(self):
        key='version:1000100';view=batch.tags_for(self.db,[key]);self.assertIsNotNone(view.journey_tags)
        self.db.execute('BEGIN');self.db.execute("UPDATE learning_question_tags SET canonical_key='new' WHERE source_key=?",(key,))
        self.assertIsNone(view.journey_tags);self.db.rollback()
        self.db.execute('BEGIN');view=batch.tags_for(self.db,[key]);changes=self.db.total_changes
        self.db.rollback();self.db.execute('BEGIN');self.assertEqual(changes,self.db.total_changes)
        self.assertIsNone(view.journey_tags);self.db.rollback()
    def test_unknown_queries_and_raw_transactions_keep_live_reader(self):
        view=batch.tags_for(self.db,['version:1000100'])
        self.assertEqual(view.execute('SELECT title FROM exams WHERE id=?',(10001,)).fetchone()[0],'Fake exam 0')
        with patch.dict(os.environ,{'MAM_TOAN_PROGRESS_READ_BATCH_V1':'1'}):
            self.raw.execute('BEGIN')
            actual=insights.progress_entries(self.handler,self.raw,SID)
            self.raw.rollback()
        self.assertEqual(actual,self.read('0'))
    def test_no_global_cache_across_new_request_or_revoked_tags(self):
        self.equal();self.raw.execute("UPDATE learning_question_tags SET canonical_key='withdrawn-alias' WHERE source_key='version:1000100'")
        self.assertIn('withdrawn-alias',self.equal()[-1]['questionKeys'])
    def test_cdnc_fallback_keeps_core_alias_even_for_retired_source(self):
        self.raw.execute("DELETE FROM learning_question_tags WHERE source_key='version:1000100'")
        self.raw.execute('INSERT INTO cdnc_bank_batches_v1 VALUES(?,?,?,?,?,?)',('f06-fake-batch','a'*64,'user_authorized_import','pending','{}',STAMP))
        self.raw.execute('INSERT INTO cdnc_question_versions_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(1000100,'f06-fake-core','b'*64,'f06-fake-batch','CD01_01','+1','FILL','typed',0,0,'fake-family','{"stem_markdown":"Synthetic QA"}','{}','c'*64))
        self.assertIn('cdnc-core:f06-fake-core',self.equal()[-1]['questionKeys'])
    def test_inherited_journey_tag_and_title_maps_keep_precedence(self):
        self.db.journey_tags={'version:1000100':{'canonical_key':'inherited','skills_json':'["qa-A"]'}}
        self.db.journey_skill_titles={'qa-A':'Pinned skill title'}
        try:
            result=self.equal();self.assertIn('inherited',result[-1]['questionKeys']);self.assertEqual(result[-1]['topicTitle'],'Pinned skill title')
        finally:del self.db.journey_tags;del self.db.journey_skill_titles
    def test_read_transaction_parity_and_large_root_guard(self):
        self.db.execute('BEGIN')
        try:self.equal()
        finally:self.db.rollback()
        large=[('x'*200000,)for _ in range(3)]
        cohort=list(batch.parts(large));self.assertEqual([len(p)for p in cohort],[1,1,1]);self.assertEqual([r for p in cohort for r in p],large)
    def test_zero_singleton_and_tied_submission_sequence(self):
        self.raw.execute('DELETE FROM exam_attempts WHERE id>10001')
        self.assertEqual(len(self.equal()),1)
        self.raw.execute('DELETE FROM exam_attempts');self.assertEqual(self.equal(),[])
    def test_pilot_mapping_and_main_tag_namespaces_do_not_share_numeric_ids(self):
        pilot=Path(self.temp.name)/'pilot.sqlite3';native=sqlite3.connect(pilot,isolation_level=None);self.raw.backup(native)
        native.execute('CREATE TABLE local_principals(main_student_id INTEGER PRIMARY KEY,pilot_student_id INTEGER)')
        native.execute('INSERT INTO local_principals VALUES(?,?)',(SID,SID+1))
        native.execute('UPDATE exam_attempts SET student_id=?',(SID+1,));native.execute('UPDATE learning_assistance SET student_id=?,attempt_key=replace(attempt_key,\'main:\',\'pilot:\')',(SID+1,));native.execute("UPDATE topics SET title='Pilot namespace',client_key=NULL");native.close()
        self.raw.execute('INSERT INTO learning_question_tags VALUES(?,?,?,?,?,?,?)',('pilot-version:1000100','pilot-alias','["qa-B"]','','',None,STAMP))
        self.handler.server.local_pilot=SimpleNamespace(path=pilot)
        result=self.equal(after='2026-12-06',before='2026-12-13');self.assertEqual(len(result),140)
        last=next(r for r in result if r['id']=='pilot:10001');self.assertIn('pilot-alias',last['questionKeys']);self.assertIn('pilot-topic:10001',last['topicKeys'])
    def test_event_publication_multi_skill_and_foreign_owner(self):
        self.raw.execute("INSERT INTO staff_users(id,login,full_name,password_hash,role,created_at)VALUES(1,'fake-admin','QA','not-a-login','admin',?)",(STAMP,))
        for index,published in enumerate(('2026-01-01T00:00:00Z','2099-01-01T00:00:00Z')):
            identity='qa-event-'+str(index);attempt='qa-attempt-'+str(index)
            spec={'equivalenceKey':'fake-equivalence','questions':[{'sourceKey':'context:fake-event','skills':['qa-A','missing'],'rubric':[{'maxPoints':1}],'mode':'typed','difficulty':None}]}
            self.raw.execute("INSERT INTO learning_events(id,title,kind,grade,month,opens_at,closes_at,results_at,duration_minutes,snapshot_json,status,created_by,created_at)VALUES(?,'Fake event','curriculum',5,'2026-12',?,?,?,10,?,'published',1,?)",(identity,STAMP,'2099-01-01T00:00:00Z',published,json.dumps(spec),STAMP))
            self.raw.execute('INSERT INTO learning_event_attempts(id,event_id,student_id,started_at,due_at,submitted_at,first_attempt,earned,maximum,grading_json,published_at)VALUES(?,?,?,?,?,?,1,1,1,?,?)',(attempt,identity,SID,STAMP,'2099-01-01T00:00:00Z',STAMP,'[]',published))
        rows=[r for r in self.equal()if r['id'].startswith('event:')];self.assertEqual(len(rows),2)
        scores={r['id']:r['score']for r in rows};self.assertEqual(scores['event:qa-attempt-0'],10);self.assertIsNone(scores['event:qa-attempt-1'])
        with patch.dict(os.environ,{'MAM_TOAN_PROGRESS_READ_BATCH_V1':'1'}):foreign=insights.progress_entries(self.handler,self.db,SID+1)
        self.assertFalse(any(r['id'].startswith('event:')for r in foreign))
    def test_school_metadata_tied_retakes_keep_visible_reader_and_snapshots(self):
        q={'id':'qa-school-q1','label':'Câu QA','responseMode':'typed','problem':'Synthetic fixture','answer':'13','grading':{'mode':'auto','expected':'13'},'steps':[],'method':'','status':'solved'}
        paper={'id':'qa-school','title':'Fake school paper','kind':'simulation','school':'qa','year':2026,'duration':60,'questions':[q],'pages':[],'source':{}}
        self.raw.execute('INSERT INTO school_paper_versions VALUES(?,?,?,?,?,?,?,?)',('qa-school-v1','qa-school',1,'simulation','qa',2026,'{}','qa'))
        for identity in('a'*32,'b'*32):self.raw.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(identity,SID,identity,'qa-school',json.dumps(paper),'["13"]',STAMP,'2099-01-01T00:00:00Z',STAMP))
        self.raw.execute('INSERT INTO learning_question_tags VALUES(?,?,?,?,?,?,?)',('school:qa-school-q1','school-alias','["qa-B"]','','1',None,STAMP))
        before=list(self.raw.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts'))
        # This synthetic legacy question has no classified policy record. Give
        # the real free-presentation reader a synthetic manifest, independent
        # of private catalogue files and without changing entitlement checks.
        from backend import school_catalogue
        policy=self.path.parent/'qa-school-policy';policy.mkdir();(policy/'learning-policy.json').write_text(json.dumps({'version':'qa-progress-only','questions':{}}),encoding='utf-8')
        school_catalogue._learning_manifest.cache_clear()
        try:
            with patch.object(school_catalogue,'D',policy):rows=[r for r in self.equal()if r['id'].startswith('school:')]
        finally:school_catalogue._learning_manifest.cache_clear()
        self.assertEqual(len(rows),2);self.assertEqual(sum(r['first']for r in rows),1)
        self.assertTrue(all(r['score']==10 for r in rows));self.assertEqual(before,list(self.raw.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts')))

if __name__=='__main__':unittest.main()
