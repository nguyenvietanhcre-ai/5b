"""Deterministic concurrent commits on synthetic WAL databases only."""
import json,os,sqlite3,threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import mail_reports as reports,mail_delivery as mail,platform_api as api,learning_insights as insights
from backend.database import initialize
import test_mail_delivery as fixture

class ReportSnapshotTests(unittest.TestCase):
    children=fixture.MailTests.children
    count=fixture.MailTests.count
    def setUp(self):
        fixture.MailTests.setUp(self)
        setting=patch.dict(os.environ,{'MAM_TOAN_REPORT_SNAPSHOT_V1':'1','MAM_TOAN_PROGRESS_READ_BATCH_V1':'1'})
        setting.start();self.addCleanup(setting.stop)
        self.ids=self.children()
        with closing(sqlite3.connect(self.path)) as db:db.execute('PRAGMA journal_mode=WAL')
        with api.connect(self.path,True) as db:
            lesson=db.execute("INSERT INTO lessons(grade_id,kind,week_no,title)VALUES(5,'weekly',1,'Synthetic snapshot lesson')").lastrowid
            for sid in self.ids:
                db.execute("INSERT INTO lesson_progress VALUES(?,?,'2026-12-08T10:00:00Z')",(sid,lesson))
                self.exam(db,sid,'main-'+str(sid))

    @staticmethod
    def exam(db,sid,label):
        eid=db.execute("INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status,owner_student_id)VALUES(?,?,5,30,'published',?)",('qa-'+label,'Synthetic '+label,sid)).lastrowid
        db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,submitted_at,earned_points,total_points,status)VALUES(?,?,'2026-12-08T10:00:00Z','2026-12-08T10:30:00Z','2026-12-08T10:10:00Z',1,1,'submitted')",(eid,sid))

    def commit(self,callback,path=None):
        def writer():
            with closing(sqlite3.connect(path or self.path,timeout=2)) as db, db:
                db.execute('PRAGMA foreign_keys=ON');callback(db)
        with ThreadPoolExecutor(max_workers=1) as executor:executor.submit(writer).result(timeout=10)

    def prepare(self):return reports.prepare(self.path,self.fid,'2026-12-06',self.server,fixture.AT)

    def saved(self,identity):
        with api.connect(self.path) as db:return json.loads(db.execute('SELECT snapshot_json FROM mail_reports WHERE id=?',(identity,)).fetchone()[0])

    def interleave(self,flag):
        original=insights.progress_entries;changed=False
        def concurrent(*args,**kwargs):
            nonlocal changed
            if not changed:
                changed=True
                def mutate(db):
                    db.execute('UPDATE exam_attempts SET earned_points=0')
                    db.execute("UPDATE lesson_progress SET first_completed_at='2026-12-14T10:00:00Z' WHERE student_id=?",(self.ids[1],))
                self.commit(mutate)
            return original(*args,**kwargs)
        with patch.dict(os.environ,{'MAM_TOAN_REPORT_SNAPSHOT_V1':flag}),patch.object(insights,'progress_entries',concurrent):
            return self.saved(self.prepare())

    def test_new_snapshot_keeps_both_children_at_precommit_facts(self):
        snapshot=self.interleave('1')
        self.assertEqual([len(c['lessons'])for c in snapshot['children']],[1,1])
        self.assertEqual([c['exercises'][0]['score']for c in snapshot['children']],[10,10])
        self.assertEqual(self.count('SELECT sum(earned_points) FROM exam_attempts'),0)

    def test_legacy_control_exposes_mixed_time_facts(self):
        snapshot=self.interleave('0')
        self.assertEqual([len(c['lessons'])for c in snapshot['children']],[1,0])
        self.assertEqual([c['exercises'][0]['score']for c in snapshot['children']],[0,0])

    def test_revocation_between_read_and_insert_blocks_new_report(self):
        original=insights.progress_entries;changed=False
        def concurrent(*args,**kwargs):
            nonlocal changed
            if not changed:
                changed=True;self.commit(lambda db:db.execute("UPDATE students SET status='inactive' WHERE id=?",(self.ids[1],)))
            return original(*args,**kwargs)
        with patch.object(insights,'progress_entries',concurrent),self.assertRaises(api.APIError):self.prepare()
        self.assertEqual(self.count('SELECT count(*) FROM mail_reports'),0)
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'),0)

    def test_approval_rechecks_every_snapshot_child(self):
        identity=self.prepare();before=self.saved(identity)
        self.commit(lambda db:db.execute("UPDATE students SET status='inactive' WHERE id=?",(self.ids[1],)))
        with self.assertRaises(api.APIError):
            with api.connect(self.path,True) as db:reports.approve(db,identity,self.admin,'',fixture.AT)
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'),0)
        self.assertEqual(self.saved(identity),before)

    def test_network_send_has_no_open_report_read_snapshot(self):
        identity=self.prepare()
        with api.connect(self.path,True) as db:reports.approve(db,identity,self.admin,'',fixture.AT)
        test=self
        class Provider(fixture.Provider):
            def send(self,payload,event):
                with closing(sqlite3.connect(test.path,timeout=.1)) as db:
                    test.assertEqual(db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0],0)
                return super().send(payload,event)
        provider=Provider();self.assertTrue(mail.run_once(self.path,fixture.AT,provider))
        self.assertEqual(len(provider.sent),1)

    def test_failure_closes_read_snapshot_and_preserves_source(self):
        with patch.object(insights,'progress_entries',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaisesRegex(RuntimeError,'synthetic failure'):self.prepare()
        with closing(sqlite3.connect(self.path,timeout=.1)) as db:self.assertEqual(db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0],0)
        self.assertEqual(self.count('SELECT count(*) FROM mail_reports'),0)
        self.assertEqual(self.count('SELECT sum(earned_points) FROM exam_attempts'),2)

    def test_flag_rollback_keeps_approved_snapshot_and_outbox(self):
        identity=self.prepare();before=self.saved(identity)
        with api.connect(self.path,True) as db:job=reports.approve(db,identity,self.admin,'',fixture.AT)
        self.commit(lambda db:db.execute('UPDATE exam_attempts SET earned_points=0'))
        with patch.dict(os.environ,{'MAM_TOAN_REPORT_SNAPSHOT_V1':'0'}):self.assertEqual(self.prepare(),identity)
        self.assertEqual(self.saved(identity),before)
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox WHERE id=?',(job,)),1)

    def test_pilot_snapshot_is_shared_by_all_children(self):
        pilot=self.path.with_name('synthetic-pilot.sqlite3');initialize(pilot);api.initialize_catalog(pilot)
        with closing(sqlite3.connect(pilot)) as db:db.execute('PRAGMA journal_mode=WAL')
        with api.connect(pilot,True) as db:
            db.execute('CREATE TABLE local_principals(main_student_id INTEGER PRIMARY KEY,pilot_student_id INTEGER NOT NULL)')
            for sid,pid in zip(self.ids,(101,102)):
                db.execute("INSERT INTO accounts(id,account_code,login_identifier,birth_year,invite_code,created_at)VALUES(?,?,?,2016,?,'2026-12-08T00:00:00Z')",(pid,'fake-'+str(pid),'pilot'+str(pid)+'@example.test','fake-invite-'+str(pid)))
                db.execute("INSERT INTO students(id,account_id,student_code,full_name,grade_level)VALUES(?,?,?,'Fake pilot child',5)",(pid,pid,'fake-'+str(pid)))
                db.execute('INSERT INTO local_principals VALUES(?,?)',(sid,pid));self.exam(db,pid,'pilot-'+str(pid))
        self.server.local_pilot=SimpleNamespace(path=pilot)
        original=insights._exam_entries;connect=api.connect;changed=False;opens=[]
        def connections(path,*args,**kwargs):
            if path==pilot:opens.append(path)
            return connect(path,*args,**kwargs)
        def concurrent(*args,**kwargs):
            nonlocal changed
            values=original(*args,**kwargs)
            if len(args)>2 and args[2]=='pilot' and not changed:
                changed=True;self.commit(lambda db:db.execute('UPDATE exam_attempts SET earned_points=0'),pilot)
            return values
        with patch.object(api,'connect',connections),patch.object(insights,'_exam_entries',concurrent):snapshot=self.saved(self.prepare())
        self.assertTrue(changed);self.assertEqual(len(opens),1)
        self.assertEqual([[e['score']for e in c['exercises']]for c in snapshot['children']],[[10,10],[10,10]])

    def publication_clock_scores(self,delay):
        clock={'at':fixture.AT};publication=api.stamp(fixture.AT+timedelta(seconds=delay))
        spec={'questions':[{'sourceKey':'context:f17-fake','skills':[],
              'rubric':[{'maxPoints':1}],'mode':'typed','difficulty':None}]}
        with api.connect(self.path,True) as db:
            db.execute("INSERT INTO learning_events(id,title,kind,grade,month,opens_at,closes_at,results_at,duration_minutes,snapshot_json,status,created_by,created_at)VALUES('f17-clock','Scheduled fake event','curriculum',5,'2026-12','2026-12-08T09:00:00Z','2026-12-08T11:00:00Z',?,10,?,'published',?,'2026-12-08T09:00:00Z')",(publication,json.dumps(spec),self.admin['id']))
            for sid in self.ids:
                db.execute("INSERT INTO learning_event_attempts(id,event_id,student_id,started_at,due_at,submitted_at,first_attempt,earned,maximum,grading_json,published_at)VALUES(?,'f17-clock',?,'2026-12-08T09:00:00Z','2026-12-08T10:00:00Z','2026-12-08T09:30:00Z',1,1,1,'[]',?)",('f17-clock-'+str(sid),sid,publication))
        original=insights.progress_entries
        def advance_clock(*args,**kwargs):
            values=original(*args,**kwargs)
            clock['at']=fixture.AT+timedelta(seconds=2)
            return values
        with patch.object(api,'now',side_effect=lambda:clock['at']),patch.object(insights,'progress_entries',advance_clock):
            snapshot=self.saved(self.prepare())
        scores=[next(e['score']for e in child['exercises']if e['title']=='Scheduled fake event')for child in snapshot['children']]
        return scores

    def test_publication_clock_cutoff_is_one_value_for_every_child(self):
        self.assertEqual(self.publication_clock_scores(1),[None,None])

    def test_previously_published_scores_remain_visible_for_every_child(self):
        self.assertEqual(self.publication_clock_scores(-1),[10,10])

    def test_immutable_report_replay_keeps_legacy_sql_cost_and_no_writes(self):
        from backend import sql_metrics as metrics
        identity=self.prepare();records=[]
        for flag in('0','1'):
            collector=metrics.Collector(True,'native')
            with patch.dict(os.environ,{'MAM_TOAN_REPORT_SNAPSHOT_V1':flag}),patch.object(metrics,'NATIVE',collector):
                with metrics.scope(collector,'http.staff'):self.assertEqual(self.prepare(),identity)
            records.append(collector.snapshot()['series']['http.staff'])
        self.assertEqual(records[1]['execAttempts'],records[0]['execAttempts'])
        self.assertEqual(records[1]['logicalChanges'],0)

    def test_begin_failure_cleans_query_only_without_masking_error(self):
        state={'queryOnly':False,'rolledBack':False}
        class Connection:
            in_transaction=False
            def execute(self,sql):
                if sql=='BEGIN':raise RuntimeError('synthetic begin failure')
                state['queryOnly']=sql.endswith('ON')
            def rollback(self):state['rolledBack']=True
        with self.assertRaisesRegex(RuntimeError,'synthetic begin failure'):
            with reports.read_snapshot(Connection()):pass
        self.assertFalse(state['queryOnly']);self.assertTrue(state['rolledBack'])

if __name__=='__main__':unittest.main()
