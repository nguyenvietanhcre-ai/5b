"""Candidate policy/claim parity on synthetic databases; no live services."""
import ast
import inspect
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import arena_candidate_reads as batch, game_claims as claims
from backend import platform_api as api
from backend.database import initialize
from backend.learning_update import usage, membership


def precheck(db, rooms, handler=None, *, action='quick', body=None, grade=5, source_pool='legacy'):
    """Execute the actual current candidate statements, including policy calls."""
    fn = ast.parse(inspect.getsource(api._arena_request_locked)).body[0]
    entering = next(n for n in fn.body if isinstance(n, ast.If) and ast.unparse(n.test)=='entering')
    statements = entering.body
    # Keep the real candidate-reader import even when it precedes the lock.
    start = min(next(i for i,n in enumerate(statements) if isinstance(n, ast.With)),
                next(i for i,n in enumerate(statements) if isinstance(n, ast.ImportFrom) and n.module=='arena_candidate_reads'))
    end = next(i for i,n in enumerate(statements) if isinstance(n, ast.Assign) and any(ast.unparse(t)=="payload['_eligibleRoomIds']" for t in n.targets))
    module = ast.Module(body=statements[start:end+1], type_ignores=[])
    ast.fix_missing_locations(module)
    space = dict(api.__dict__)
    space.update(db=db, arena=SimpleNamespace(lock=threading.RLock(), rooms={r.get('code',str(i)):r for i,r in enumerate(rooms)}),
                 claims=claims, usage=usage, action=action,body=body or {},grade=grade,payload={'sourcePool':source_pool},
                 handler=handler or SimpleNamespace(server=SimpleNamespace(game_claim_clock=lambda:1000000000000)))
    exec(compile(module, '<actual-arena-candidate-precheck>', 'exec'), space)
    return space['payload']['_eligibleRoomIds']


def seed(db, n):
    for i in range(n):
        aid, sid = 11001+i, 71001+i  # Deliberately different principal namespaces.
        db.execute("INSERT INTO accounts(id,account_code,login_identifier,birth_year,invite_code,created_at)VALUES(?,?,?,2016,?,'2026-12-21T00:00:00Z')",(aid,'QA-A'+str(i),'qa-'+str(i)+'@example.invalid','QA-I'+str(i)))
        db.execute("INSERT INTO students(id,account_id,student_code,full_name,grade_level)VALUES(?,?,?,'Synthetic',5)",(sid,aid,'QA-S'+str(i)))


def rooms(n):
    return [{'id':'qa-room-'+str(i),'status':'waiting','grade':1 if i%2 else 5,'sourcePool':'legacy',
             'players':{'qa-token-'+str(i):{'accountId':11001+i}}} for i in range(n)]


class CandidateReadsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(__file__).resolve().parents[1]/'work'/'arena-candidate-reads-qa';root.mkdir(parents=True,exist_ok=True)
        cls.temp=tempfile.TemporaryDirectory(dir=root);cls.root=Path(cls.temp.name);cls.base=cls.root/'base.sqlite3'
        initialize(cls.base)
        with api.connect(cls.base,True)as db: seed(db,12)

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    def database(self, name):
        path=self.root/(self.id().rsplit('.',1)[1]+'-'+name+'.sqlite3')
        shutil.copy2(self.base,path)
        return path

    def test_selected_single_uses_batch_with_policy_parity_and_flag_rollback(self):
        path=self.database('selected-single')
        one=rooms(1);one[0].update(code='QA00000',difficulty=0,scope='weekly',public=True)
        with api.connect(path,True)as db,patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}):
            with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'0'}):
                self.assertIs(batch.candidate_view(db,one),db)
                before=precheck(db,one)
            with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):
                self.assertIsInstance(batch.candidate_view(db,one),batch.CandidateReads)
                self.assertEqual(precheck(db,one),before)

    def compare(self, setup=lambda db:None, selected=None):
        results=[]
        for flag in('0','1'):
            path=self.database(flag)
            with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':flag}),patch.object(api.time,'time',return_value=1000000000):
                with api.connect(path,True)as db:
                    setup(db)
                    before=db.total_changes
                    value=precheck(db,selected or rooms(12))
                    changes=db.total_changes-before
                    state={table:[tuple(r)for r in db.execute('SELECT * FROM '+table+' ORDER BY 1,2')] for table in('game_claims','game_claim_requests','daily_usage','accounts','students','arena_discipline_events')}
                    self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchone())
                    results.append((value,changes,state))
        self.assertEqual(results[0],results[1])
        return results[1]

    def test_no_claim_and_foreign_grade_keep_candidates_and_zero_writes(self):
        value,changes,_=self.compare()
        self.assertEqual(value,[r['id']for r in rooms(12)]);self.assertEqual(changes,0)

    def test_missing_principal_and_exhausted_budget_match_legacy(self):
        selected=rooms(12)+[{'id':'missing','status':'waiting','players':{'x':{'accountId':999999}}}]
        def setup(db):
            day=api.now().astimezone(api.VN).date().isoformat()
            for i in range(3):db.execute('INSERT INTO daily_usage VALUES(?,?,?,?)',(71001,day,'human','used-'+str(i)))
            db.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z' WHERE id=11002")
            for i in range(4):db.execute('INSERT INTO daily_usage VALUES(?,?,?,?)',(71002,day,'human','paid-'+str(i)))
        value,_,_=self.compare(setup,selected)
        self.assertNotIn('qa-room-0',value);self.assertNotIn('missing',value);self.assertIn('qa-room-1',value)

    def test_old_day_charge_is_still_idempotent_and_counts_all_usage_categories(self):
        def setup(db):
            day=api.now().astimezone(api.VN).date().isoformat()
            for i in range(3):db.execute('INSERT INTO daily_usage VALUES(?,?,?,?)',(71001,day,'human','used-'+str(i)))
            db.execute('INSERT INTO daily_usage VALUES(?,?,?,?)',(71001,'2000-01-01','human','qa-room-0'))
            db.execute('INSERT INTO daily_usage VALUES(?,?,?,?)',(71001,day,'bot','used-bot'))
        self.assertIn('qa-room-0',self.compare(setup)[0])

    def test_legacy_identifier_affinity_keeps_existing_resolution(self):
        selected=rooms(12);selected[0]['players']['qa-token-0']['accountId']='11001'
        self.assertIn('qa-room-0',self.compare(selected=selected)[0])

    def add_claim(self, db, sid, *, game='duel', mode='bot', room='old-room', expires=999999999999):
        aid=11001+sid-71001
        with patch.object(claims.secrets,'token_hex',return_value='qa-claim-'+str(sid)):
            row=claims.bind(SimpleNamespace(server=SimpleNamespace(game_claim_clock=lambda:1000000000000)),db,{'student_id':sid,'account_id':aid},game,mode,room,'legacy',{'resumeUrl':'/qa/'},expires)
        db.execute("INSERT INTO game_claim_requests VALUES(?,?,?,?,?,?,'active','{}',?)",(sid,'qa-request-'+str(sid),'qa-signature',row['claim_id'],game,room,1000000000000))

    def test_expired_claim_cleanup_and_duplicate_occupant_order_are_identical(self):
        selected=rooms(12);selected.insert(1,{**selected[0],'id':'same-student-again'})
        def setup(db):
            self.add_claim(db,71001)
            self.add_claim(db,71002,expires=1000000100000)
            self.add_claim(db,71003,mode='human',room='missing-duel',expires=1000000100000)
            self.add_claim(db,71004,game='boss',mode='human',room='missing-boss',expires=1000000100000)
            self.add_claim(db,71005,game='capture_flag',mode='human',room='missing-group',expires=1000000100000)
        value,changes,state=self.compare(setup,selected)
        self.assertIn('same-student-again',value);self.assertNotIn('qa-room-1',value)
        self.assertGreater(changes,0);self.assertEqual([r[0]for r in state['game_claims']],[71002])

    def test_live_duel_generation_is_not_closed_and_only_same_room_eligible(self):
        def setup(db):
            db.execute("INSERT INTO duels(id,grade_id,mode,status,difficulty,curriculum_mode,settings_json,created_at)VALUES(9001,5,'public','waiting',1,'weekly','{}','2026-12-21T00:00:00Z')")
            db.execute("INSERT INTO arena_members(room_id,student_id,duel_id,token_hash)VALUES('qa-room-0',71001,9001,'qa-token')")
            self.add_claim(db,71001,mode='human',room='qa-room-0',expires=1)
        value,changes,state=self.compare(setup)
        self.assertIn('qa-room-0',value);self.assertEqual(changes,0);self.assertEqual(len(state['game_claims']),1)

    def test_rights_and_usage_are_live_after_any_write(self):
        path=self.database('invalidation')
        with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}),api.connect(path,True)as db:
            view=batch.candidate_view(db,rooms(12));self.assertIsInstance(view,batch.CandidateReads)
            self.assertEqual(membership(view,{'account_id':11001}),'Free')
            db.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z' WHERE id=11001")
            self.assertEqual(membership(view,{'account_id':11001}),'VIP');self.assertFalse(view.valid)
            self.assertIsNone(view.accounts)

    def test_all_membership_sources_and_null_periods_match_at_time_boundaries(self):
        # Metadata-only unit fixture. Full-schema claim/transaction cases above
        # independently enforce foreign keys; these rows exercise policy reads.
        db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row;self.addCleanup(db.close)
        db.execute('ATTACH DATABASE ? AS fixture',(str(self.base),))
        for name in('accounts','students','game_claims','arena_discipline_events','daily_usage','access_entitlements','child_referral_periods','family_referral_rewards_v4','family_signup_trials_v1','system_settings'):
            db.execute('CREATE TABLE '+name+' AS SELECT * FROM fixture.'+name+' WHERE 0')
        for name in('accounts','students','system_settings'):
            db.execute('INSERT INTO '+name+' SELECT * FROM fixture.'+name)
        db.execute("UPDATE accounts SET vip_expires_at='2026-12-22T00:00:00Z' WHERE id=11002")
        db.execute("UPDATE accounts SET vip_plus_expires_at='2026-12-22T00:00:00Z' WHERE id=11003")
        db.execute("INSERT INTO access_entitlements(account_id,starts_at,ends_at)VALUES(11004,'2026-12-20T00:00:00Z',NULL)")
        for aid,tier,start,end in((11001,'VIP+',None,None),(11005,'VIP','2026-12-20T00:00:00Z','2026-12-22T00:00:00Z'),(11006,'VIP+','2026-12-20T00:00:00Z','2026-12-22T00:00:00Z')):
            db.execute('INSERT INTO child_referral_periods(account_id,tier,starts_at,ends_at)VALUES(?,?,?,?)',(aid,tier,start,end))
        for sid,tier,revoked in((71007,'VIP',None),(71008,'VIP+',None),(71012,'VIP+','2026-12-21T00:00:00Z')):
            db.execute("INSERT INTO family_referral_rewards_v4(student_id,tier,starts_at,ends_at,revoked_at)VALUES(?,?,'2026-12-20T00:00:00Z','2026-12-22T00:00:00Z',?)",(sid,tier,revoked))
        for sid,end in((71009,'2026-12-22T00:00:00Z'),(71010,'2026-12-21T00:00:00Z'),(71011,'2026-12-22T00:00:00Z')):
            db.execute("INSERT INTO family_signup_trials_v1(student_id,starts_at,ends_at)VALUES(?,'2026-12-20T00:00:00Z',?)",(sid,end))
        db.execute("UPDATE accounts SET status='inactive' WHERE id=11011")
        from backend.transaction_memo import TransactionMemo
        db=TransactionMemo(db)
        with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}):
            view=batch.candidate_view(db,rooms(12));self.assertIsInstance(view,batch.CandidateReads)
            for stamp in('2026-12-19T23:59:59Z','2026-12-20T00:00:00Z','2026-12-21T00:00:00Z','2026-12-22T00:00:00Z'):
                # learning_update imports stamp directly; patch both aliases so
                # this synthetic boundary never depends on the wall clock.
                with patch.object(api,'stamp',return_value=stamp),patch('backend.learning_update.stamp',return_value=stamp):
                    old=[membership(db,{'account_id':11001+i})for i in range(12)]
                    new=[membership(view,{'account_id':11001+i})for i in range(12)]
                    self.assertEqual(old,new,stamp)
                    if stamp=='2026-12-21T00:00:00Z':self.assertEqual(new,['Free','VIP','VIP+','SVip','VIP','VIP+','VIP','VIP+','VIP+','Free','Free','Free'])

    def test_reconcile_write_invalidates_before_following_occupant_reads(self):
        path=self.database('claim-invalidation')
        with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}),api.connect(path,True)as db:
            self.add_claim(db,71001)
            view=batch.candidate_view(db,rooms(12))
            handler=SimpleNamespace(server=SimpleNamespace(game_claim_clock=lambda:1000000000000))
            self.assertTrue(claims.occupants_available(handler,view,'duel','qa-room-0',[71001]))
            self.assertFalse(view.valid);self.assertIsNone(view.claims)
            self.assertIsNone(claims._row(view,71001))

    def test_external_transaction_boundary_invalidates_even_with_same_change_count(self):
        path=self.database('transaction-epoch')
        with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}),api.connect(path,True)as db:
            db.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z' WHERE id=11001")
            view=batch.candidate_view(db,rooms(12));before=db.total_changes
            self.assertEqual(membership(view,{'account_id':11001}),'VIP')
            db.rollback();db.execute('BEGIN IMMEDIATE')
            self.assertEqual(before,db.total_changes)
            self.assertEqual(membership(view,{'account_id':11001}),'Free');self.assertFalse(view.valid)

    def test_budget_fallback_and_small_cohort_do_not_write(self):
        path=self.database('bounded')
        with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}),api.connect(path,True)as db:
            before=db.total_changes
            with patch.object(batch,'MAX_BYTES',100):self.assertIs(batch.candidate_view(db,rooms(12)),db)
            self.assertIs(batch.candidate_view(db,rooms(1)),db)
            self.assertIs(batch.candidate_view(db,rooms(12)*50),db)
            self.assertEqual(before,db.total_changes)

    def test_rollback_and_unknown_or_unloaded_pair_reads_remain_authoritative(self):
        path=self.database('rollback')
        with patch.dict(os.environ,{'MAM_TOAN_ARENA_READ_BATCH_V1':'1'}),api.connect(path,True)as db:
            db.execute("INSERT INTO daily_usage VALUES(71001,'2000-01-01','human','qa-room-1')")
            view=batch.candidate_view(db,rooms(12))
            self.assertTrue(view.execute("SELECT 1 FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?",(71001,'qa-room-1')).fetchone())
            self.assertEqual(view.execute('SELECT full_name FROM students WHERE id=?',(71001,)).fetchone()[0],'Synthetic')
            view.rollback()
            self.assertIsNone(view.execute("SELECT 1 FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?",(71001,'qa-room-1')).fetchone())


if __name__=='__main__':unittest.main()
