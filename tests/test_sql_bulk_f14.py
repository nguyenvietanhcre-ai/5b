"""Synthetic policy, ledger, replay and atomicity checks for F14."""
import json
import random
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import boss_core as core, boss_rewards_batch as boss_batch
from backend import question_feedback as feedback, question_feedback_batch as feedback_batch


def rows(db):
    names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {n: sorted([tuple(r) for r in db.execute('SELECT * FROM "'+n+'"')], key=repr) for n in names}


def clone(db):
    copy=sqlite3.connect(':memory:');copy.row_factory=sqlite3.Row;db.backup(copy);return copy


def boss_fixture(n, seed=0, status='defeated', day='2026-12-22', partial=False, missing=False):
    db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
    db.executescript(core.SCHEMA+'''
        ALTER TABLE boss_members ADD COLUMN answer_seconds INTEGER NOT NULL DEFAULT 0;
        CREATE TABLE student_companions(student_id INTEGER PRIMARY KEY,xp INTEGER NOT NULL);
        CREATE TABLE boss_decorations(event_id TEXT,student_id INTEGER,boss TEXT,awarded_at INTEGER,
                                     expires_at INTEGER,PRIMARY KEY(event_id,student_id));
        CREATE TABLE accounts(id INTEGER PRIMARY KEY,revision INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE students(id INTEGER PRIMARY KEY,full_name TEXT,account_id INTEGER);
        CREATE TRIGGER companion_admin_profile_revision AFTER UPDATE OF xp ON student_companions
        WHEN NEW.xp<>OLD.xp BEGIN
          UPDATE accounts SET revision=revision+1 WHERE id=(SELECT account_id FROM students WHERE id=NEW.student_id);
        END;
        CREATE INDEX boss_day_test ON boss_events(day,opens_at,id);
    ''')
    db.execute("INSERT INTO boss_events VALUES('e','Boss',?,'current',100,200,100,0,?,1,0)",(day,status))
    rng=random.Random(seed)
    for identity,opens in [('a',90),('b',100),('z',100),('later',110)]:
        db.execute('INSERT INTO boss_events VALUES(?,?,?,?,?,?,100,100,\'expired\',NULL,1)',
                   (identity,'Boss',day,identity,opens,opens+100))
    for sid in range(1,n+1):
        db.execute('INSERT INTO accounts(id)VALUES(?)',(sid,))
        db.execute('INSERT INTO students VALUES(?,?,?)',(sid,'QA '+str(sid),sid))
        submitted=rng.choice([0,1,2,3]) if seed else 2
        correct=rng.randint(0,submitted) if seed else 1
        db.execute('INSERT INTO boss_members(event_id,student_id,grade,submitted,correct,answer_seconds) VALUES(?,?,?,?,?,?)',
                   ('e',sid,1+sid%5,submitted,correct,rng.choice([0,7,15])))
        if not missing or sid != n:
            db.execute('INSERT INTO student_companions VALUES(?,?)',(sid,rng.choice([0,30,999999999,1000000000])))
        if seed and rng.random()<0.4:
            prior=rng.choice(['a','b','z','later'])
            db.execute('INSERT INTO boss_members(event_id,student_id,grade,submitted) VALUES(?,?,1,?)',(prior,sid,rng.choice([0,1])))
        if partial:
            for kind,xp in [('participation',4),('top',3)]:
                if sid%2:db.execute('INSERT INTO boss_rewards VALUES(?,?,?,?)',('e',sid,kind,xp))
    db.commit();return db


class BossBulkTests(unittest.TestCase):
    def parity(self,db,now=300,wanted=True):
        other=clone(db);self.addCleanup(other.close)
        with db:a=core._settle_legacy(db,'e',now,_return_rewards=wanted)
        with other:b=boss_batch.settle(other,'e',now,return_rewards=wanted)
        self.assertEqual(a,b);self.assertEqual(rows(db),rows(other))
        before=rows(other)
        with other:self.assertEqual(b,boss_batch.settle(other,'e',now,return_rewards=wanted))
        self.assertEqual(before,rows(other))

    def test_sizes_and_partial_ledger_exact_policy(self):
        for n in (0,1,2,50,1000):
            for day,status in [('2026-12-22','defeated'),('2026-12-26','defeated'),('2026-12-22','expired')]:
                with self.subTest(n=n,day=day,status=status):
                    db=boss_fixture(n,day=day,status=status,partial=True)
                    try:self.parity(db)
                    finally:db.close()

    def test_random_ties_prior_events_unsent_grades_caps_and_first_day(self):
        for seed in range(1,101):
            db=boss_fixture(seed%26,seed,partial=bool(seed%2),day='2026-12-26' if seed%3 else '2026-12-22')
            try:
                with self.subTest(seed=seed):self.parity(db,wanted=bool(seed%2))
            finally:db.close()

    def test_first_event_tie_and_final_zero_score_golden(self):
        db=boss_fixture(3);self.addCleanup(db.close)
        db.execute("UPDATE boss_members SET correct=0 WHERE student_id=1")
        db.execute("UPDATE boss_members SET correct=2,answer_seconds=7 WHERE student_id IN(2,3)")
        db.execute("INSERT INTO boss_members(event_id,student_id,grade,submitted) VALUES('b',2,1,1)")
        db.commit()
        with db:result=boss_batch.settle(db,'e',300)
        self.assertEqual([(r['student_id'],r['kind'],r['xp']) for r in result],
                         [(1,'final',2),(1,'participation',4),(1,'victory',8),
                          (3,'participation',4),(3,'top',3),(3,'victory',8)])
        self.assertEqual(db.execute('SELECT count(*) FROM boss_decorations').fetchone()[0],3)

    def test_missing_mascot_and_injected_failure_roll_back_every_cell(self):
        for missing,trigger in [(True,None),(False,'student_companions'),(False,'boss_events')]:
            for function in (core._settle_legacy,boss_batch.settle):
                db=boss_fixture(5,missing=missing);self.addCleanup(db.close)
                if trigger:db.execute('CREATE TRIGGER fail_update BEFORE UPDATE ON '+trigger+" BEGIN SELECT RAISE(ABORT,'QA failure');END")
                db.commit();before=rows(db)
                with self.assertRaises((ValueError,sqlite3.IntegrityError)):
                    with db:function(db,'e',300)
                self.assertEqual(before,rows(db))

    def test_missing_mascot_when_all_rewards_exist_is_allowed(self):
        db=boss_fixture(2,missing=True);self.addCleanup(db.close)
        for kind,xp in [('participation',4),('victory',8),('top',3),('final',2)]:
            for sid in (1,2):db.execute('INSERT INTO boss_rewards VALUES(?,?,?,?)',('e',sid,kind,xp))
        db.commit();self.parity(db)

    def test_active_unknown_and_expiry_boundaries(self):
        for function in (core._settle_legacy,boss_batch.settle):
            db=boss_fixture(2,status='open');self.addCleanup(db.close)
            with self.assertRaisesRegex(ValueError,'Unknown'):function(db,'no-event',300)
            with self.assertRaisesRegex(ValueError,'active'):function(db,'e',199)
        db=boss_fixture(2,status='open');self.addCleanup(db.close);self.parity(db,now=200)

    def test_legacy_retry_after_new_ledger_preserves_awards_and_xp(self):
        db=boss_fixture(50,partial=True);self.addCleanup(db.close)
        with db:boss_batch.settle(db,'e',300)
        before=rows(db)
        with db:
            db.execute("UPDATE boss_events SET settled=0 WHERE id='e'")
            core._settle_legacy(db,'e',300)
        self.assertEqual(before,rows(db))

    def test_unexpected_ignored_reward_insert_cannot_credit_xp(self):
        db=boss_fixture(50);self.addCleanup(db.close)
        db.execute("CREATE TRIGGER qa_ignore BEFORE INSERT ON boss_rewards WHEN new.student_id=2 BEGIN SELECT RAISE(IGNORE);END")
        db.commit();before=rows(db)
        with self.assertRaisesRegex(ValueError,'ledger changed'):
            with db:boss_batch.settle(db,'e',300)
        self.assertEqual(before,rows(db))

    def test_batch_statements_stay_within_conservative_bind_limit(self):
        class Capture:
            def __init__(self,db):self.db=db;self.binds=[]
            def execute(self,sql,args=()):
                self.binds.append(len(args));return self.db.execute(sql,args)
        db=boss_fixture(1000,partial=True);self.addCleanup(db.close);spy=Capture(db)
        with db:boss_batch.settle(spy,'e',300)
        self.assertLessEqual(max(spy.binds),96);self.assertGreater(max(spy.binds),80)
        db=feedback_fixture(1000);self.addCleanup(db.close);spy=Capture(db)
        related=db.execute('SELECT *FROM question_reports_v1 ORDER BY id DESC').fetchall()
        with db:feedback_batch.decide_related(spy,related,'accepted','QA message','core',{'id':1})
        self.assertLessEqual(max(spy.binds),96);self.assertGreater(max(spy.binds),80)

    def test_revision_golden_at_each_cap_boundary(self):
        for xp,revision in [(0,5),(999999999,2),(1000000000,1)]:
            db=boss_fixture(2);self.addCleanup(db.close)
            db.execute('UPDATE student_companions SET xp=?',(xp,))
            db.execute("UPDATE boss_members SET answer_seconds=0 WHERE event_id='e'")
            db.execute('UPDATE accounts SET revision=1');db.commit()
            with db:boss_batch.settle(db,'e',300)
            self.assertEqual(db.execute('SELECT revision FROM accounts WHERE id=1').fetchone()[0],revision)


def feedback_fixture(n,seed=0,conflicts=True):
    db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
    db.executescript('CREATE TABLE students(id INTEGER PRIMARY KEY,full_name TEXT);CREATE TABLE staff_users(id INTEGER PRIMARY KEY);')
    migration=Path(feedback.__file__).parent/'migrations/0083_question_feedback.sql'
    db.executescript(migration.read_text(encoding='utf-8').split('CREATE INDEX practice_history_main_v1')[0])
    db.execute('INSERT INTO staff_users VALUES(1)');db.executemany('INSERT INTO students VALUES(?,?)',[(i,'QA'+str(i))for i in range(1,8)])
    rng=random.Random(seed)
    for identity in range(1,n+1):
        db.execute('''INSERT INTO question_reports_v1
            (id,student_id,provider,attempt_key,position,source_kind,source_key,core_id,wallet_kind,charge_key,
             refund_source,question_json,reason,created_at) VALUES(?,?,'main','qa',1,'native',?,?,?,?,?,'{}','qa','old')''',
            (identity,1+identity%7,str(identity),rng.choice([None,1,2]),
             rng.choice(['question_advanced','question_thinking','unsupported',None]),
             rng.choice(['charge-A','charge-B','',None]),rng.choice(['wallet','trial:9',None])))
    if conflicts and n>2:
        first=db.execute('SELECT * FROM question_reports_v1 WHERE id=1').fetchone()
        # Duplicate report can make INSERT OR IGNORE fail even with a fresh claim.
        db.execute("INSERT INTO question_feedback_notices_v1(student_id,report_id,message,claim_key,created_at)VALUES(?,1,'prior',NULL,'old')",(first['student_id'],))
        db.execute("INSERT INTO question_feedback_notices_v1(student_id,report_id,message,claim_key,created_at)VALUES(3,2,'prior','charge-A:1','old')")
    db.commit();return db


class FeedbackBulkTests(unittest.TestCase):
    def test_sparse_related_ids_and_varying_stamps_leave_other_reports_untouched(self):
        db=feedback_fixture(100);other=clone(db);self.addCleanup(db.close);self.addCleanup(other.close)
        related=db.execute('SELECT *FROM question_reports_v1 WHERE id IN(2,5,6,10,14,15,18) ORDER BY id DESC').fetchall()
        def stamps():
            return [str(i//3)for i in range(len(related)*2)]
        with patch.object(feedback.api,'stamp',side_effect=stamps()),db:
            feedback._decide_related_legacy(db,related,'accepted','QA message','variant',{'id':1})
        with patch.object(feedback.api,'stamp',side_effect=stamps()),other:
            feedback_batch.decide_related(other,related,'accepted','QA message','variant',{'id':1})
        self.assertEqual(rows(db),rows(other))
        self.assertEqual(other.execute("SELECT count(*)FROM question_reports_v1 WHERE status='pending'").fetchone()[0],93)

    def test_exact_notices_decisions_claim_first_winner_and_no_wallet_credit(self):
        for n in (0,1,2,50,1000):
            for action in ('accepted','rejected'):
                db=feedback_fixture(n);other=clone(db);self.addCleanup(db.close);self.addCleanup(other.close)
                related=db.execute('SELECT * FROM question_reports_v1 ORDER BY id DESC').fetchall()
                with self.subTest(n=n,action=action),patch.object(feedback.api,'stamp',return_value='2026-12-22T00:00:00Z'):
                    with db:feedback._decide_related_legacy(db,related,action,'Đã kiểm tra đầy đủ.','core',{'id':1})
                    with other:feedback_batch.decide_related(other,related,action,'Đã kiểm tra đầy đủ.','core',{'id':1})
                    self.assertEqual(rows(db),rows(other))
                    before=rows(other)
                    with other:feedback_batch.decide_related(other,related,action,'Đã kiểm tra đầy đủ.','core',{'id':1})
                    self.assertEqual(before,rows(other))

    def test_random_claim_and_report_collisions(self):
        for seed in range(30):
            db=feedback_fixture(50,seed);other=clone(db)
            try:
                related=db.execute('SELECT * FROM question_reports_v1 ORDER BY id').fetchall()
                with patch.object(feedback.api,'stamp',return_value='now'):
                    with db:feedback._decide_related_legacy(db,related,'accepted','QA message','variant',{'id':1})
                    with other:feedback_batch.decide_related(other,related,'accepted','QA message','variant',{'id':1})
                self.assertEqual(rows(db),rows(other),seed)
            finally:db.close();other.close()

    def test_atomic_notice_failure(self):
        db=feedback_fixture(10);self.addCleanup(db.close)
        db.execute("CREATE TRIGGER qa_fail BEFORE INSERT ON question_feedback_notices_v1 WHEN new.report_id=7 BEGIN SELECT RAISE(ABORT,'notice QA failure');END")
        db.commit();before=rows(db);related=db.execute('SELECT * FROM question_reports_v1').fetchall()
        with self.assertRaises(sqlite3.IntegrityError):
            with db:feedback_batch.decide_related(db,related,'accepted','QA message','core',{'id':1})
        self.assertEqual(before,rows(db))

    def test_counts_and_empty_statuses_use_same_totals(self):
        db=feedback_fixture(100);self.addCleanup(db.close)
        db.execute("UPDATE question_reports_v1 SET status=CASE WHEN id%3=0 THEN 'accepted' WHEN id%3=1 THEN 'rejected' ELSE 'pending' END")
        for status in ('all','pending','accepted','rejected'):
            total=db.execute('SELECT count(*) FROM question_reports_v1'+(''if status=='all'else' WHERE status=?'),()if status=='all'else(status,)).fetchone()[0]
            pending=db.execute("SELECT count(*) FROM question_reports_v1 WHERE status='pending'").fetchone()[0]
            sql=[];db.set_trace_callback(sql.append)
            self.assertEqual(feedback_batch.counts(db,status),(total,pending));db.set_trace_callback(None)
            self.assertEqual(len(sql),1)


if __name__=='__main__':unittest.main()
