import asyncio,json,sqlite3,time
from contextlib import contextmanager,closing
from datetime import timedelta,datetime
from unittest.mock import patch
import unittest
import test_practice_unlocks_v2 as fixtures
from backend import platform_api as api,member_entitlements as wallet,entitlement_reconciliation as reconcile,practice_projector
from backend.asgi_server import Application

class CapacityBootstrapTests(unittest.TestCase):
    def setUp(self):fixtures.PracticeUnlockTests.setUp(self)
    def test_warm_bootstrap_is_read_only_and_metadata_has_no_question_answers(self):
        first=self.client.call('practice-bootstrap');statements=[];real=api.connect
        @contextmanager
        def trace(*args,**kwargs):
            with real(*args,**kwargs) as db:
                db.set_trace_callback(statements.append)
                try:yield db
                finally:db.set_trace_callback(None)
        with patch.object(api,'connect',trace):second=self.client.call('practice-bootstrap')
        self.assertEqual(first['practice']['balances'],second['practice']['balances'])
        self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','BEGIN IMMEDIATE')) for s in statements))
        self.assertTrue(second['snapshot']['authenticated']);self.assertEqual(second['practice']['studentId'],self.session['student_id'])
        for exam in second['snapshot']['state']['exams'].values():self.assertNotIn('questions',exam);self.assertNotIn('answers',exam)
    def test_compact_projector_preserves_every_legacy_practice_field(self):
        result=self.client.call('practice-bootstrap');instant=api.now();epoch=time.time()
        with api.connect(self.path,True) as db,patch.object(api,'now',return_value=instant),patch('time.time',return_value=epoch):
            session=api.read_session(self.client,db)
            old=api.state_view(db,session,read_only=True,practice_only=True)
            new=practice_projector.snapshot(db,session,result['practice'])
        self.assertEqual(old,new)
    def test_vip_change_invalidates_marker_and_grants_once(self):
        self.client.call('practice-bootstrap');sid=self.session['student_id']
        with api.connect(self.path,True) as db:
            db.execute('UPDATE accounts SET vip_plus_expires_at=? WHERE id=?',(api.stamp(api.now()+timedelta(days=400)),self.session['account_id']))
            self.assertTrue(reconcile.needs_sync(db,sid))
        result=self.client.call('practice-bootstrap');self.assertEqual(result['snapshot']['account']['membership'],'VIP+')
        self.assertEqual(result['practice']['balances']['question_advanced']['remaining'],100)
        with api.connect(self.path) as db:count=db.execute('SELECT count(*) FROM entitlement_grants_v1').fetchone()[0];self.assertFalse(reconcile.needs_sync(db,sid))
        self.client.call('practice-bootstrap')
        with api.connect(self.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM entitlement_grants_v1').fetchone()[0],count)
    def test_cycle_deadline_and_policy_revision_reconcile_without_duplicate_grants(self):
        sid=self.session['student_id']
        with api.connect(self.path,True) as db:
            db.execute('UPDATE accounts SET vip_expires_at=? WHERE id=?',(api.stamp(api.now()+timedelta(days=400)),self.session['account_id']));wallet.sync(db,sid)
            deadline=db.execute('SELECT next_due_at FROM entitlement_sync_state_v3 WHERE student_id=?',(sid,)).fetchone()[0]
            future=datetime.fromisoformat(deadline.replace('Z','+00:00'))+timedelta(seconds=1)
            with patch.object(api,'now',return_value=future):
                self.assertTrue(reconcile.needs_sync(db,sid));wallet.sync(db,sid);self.assertFalse(reconcile.needs_sync(db,sid))
            db.execute('UPDATE membership_epoch_v1 SET starts_at=starts_at');self.assertTrue(reconcile.needs_sync(db,sid))
    def test_manual_wallet_grant_is_immediately_visible_without_reconciliation(self):
        self.client.call('practice-bootstrap');fixtures.PracticeUnlockTests.grant(self,'exam_general',3)
        result=self.client.call('practice-bootstrap');self.assertEqual(result['practice']['balances']['exam_general']['remaining'],3)
    def test_draft_mutation_omits_questions_but_resume_preserves_full_draft(self):
        from backend import practice_exports as practice
        with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 3")]
        with patch.object(practice,'pool',return_value=ids):exam=self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':'capacity-mutation-case'})['exam']
        key=exam['id'];answer=exam['questions'][0]['options'][0]
        update=self.client.call('exams/'+key+'/answers?view=mutation',{'position':1,'answer':answer,'revision':exam['revision']})['exam']
        self.assertTrue(update['mutationOnly']);self.assertNotIn('questions',update);self.assertEqual(update['answers']['1'],answer)
        full=self.client.call('exams/'+key)['exam'];self.assertEqual(len(full['questions']),3);self.assertEqual(full['answers']['1'],answer)
    def test_stateless_workers_never_accept_game_actions(self):
        from backend.capacity_worker import dispatch,eligible
        self.assertFalse(eligible('/api/v1/arena'))
        with self.assertRaises(ValueError):dispatch({'method':'POST','path':'/api/v1/arena'},b'{}')
    def test_study_session_keeps_progress_and_metadata_without_loading_question_bodies(self):
        from backend import practice_exports as practice
        with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 3")]
        with patch.object(practice,'pool',return_value=ids):exam=self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':'study-summary-case'})['exam']
        snapshot=self.client.call('session?view=study')
        item=snapshot['state']['exams'][exam['id']]
        self.assertEqual(item['id'],exam['id']);self.assertIsNone(item['submittedAt']);self.assertTrue(item['summaryOnly'])
        self.assertNotIn('questions',item);self.assertIn('completed',snapshot['state'])
        full=self.client.call('exams/'+exam['id'])['exam'];self.assertEqual(len(full['questions']),3)
    def test_boss_common_packet_exposes_only_visible_fields_and_own_mine_flags(self):
        from backend.boss_common import packet
        shared={'base':dict(id='qa',status='open',hp=3,maxHp=3,closesAt=1000,playersOnline=2,question={'answer':'private'}),'players':[dict(sid=9,name='Bạn A',mascot='sprout',xp=1)],'boards':{5:[dict(sid=9,name='Bạn A',damage=1,seconds=2)]},'ranks':{9:1},'serverTime':100}
        own=json.loads(packet(shared,9,5));other=json.loads(packet(shared,10,5))
        self.assertTrue(own['common']['leaderboard'][0]['mine']);self.assertFalse(other['common']['leaderboard'][0]['mine'])
        self.assertNotIn('question',own['common']);self.assertNotIn('sid',own['common']['players'][0]);self.assertIsNone(other['common']['gradeRank'])
    def test_asgi_adapter_reads_subprotocols_from_wsproto_scope(self):
        from backend.asgi_server import RequestHandler
        h=RequestHandler(self.client.server,{'type':'websocket','path':'/api/v1/games/live','headers':[],'subprotocols':['5bmath-live','csrf.test','ctx.test']})
        self.assertEqual(h.headers['Sec-WebSocket-Protocol'],'5bmath-live, csrf.test, ctx.test')
        worker=RequestHandler(self.client.server,{'path':'/api/v1/practice-bootstrap','headers':[]})
        self.assertIsNone(worker.headers.get('Sec-WebSocket-Protocol'))
    def test_video_hashing_does_not_hold_writer_and_revocation_is_rechecked(self):
        import io
        from pathlib import Path
        from backend import dictionary_videos as videos
        row={'id':'g5-capacity-fixture','grade':5,'dictionaryTypeCode':'QA','sha256':'a'*64}
        def verify(*args):
            with api.connect(self.path,True) as db:
                db.execute("UPDATE auth_sessions SET expires_at='2000-01-01T00:00:00Z'")
            return io.BytesIO(b'QA'),2,240
        with patch.object(videos,'_root',return_value=Path('.')),patch.object(videos,'_catalogue',return_value={'videos':[row]}),patch.object(videos,'_ready',side_effect=verify):
            with self.assertRaises(api.APIError) as error:self.client.call('dictionary-videos')
        self.assertEqual(error.exception.status,403)
    def test_video_metadata_cache_invalidates_when_any_source_changes(self):
        import hashlib,tempfile
        from pathlib import Path
        from backend import dictionary_videos as videos
        root=Path(self.temp.name)/'video-cache';identity='g5-capacity-fixture';content=b'X'*2048
        names=['scripts/'+identity+'.json','receipts/'+identity+'.json','recipes/render.py','recipes/qa.py','recipes/pipeline.py','media/'+identity+'.mp4']
        for name in names:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(content if name.endswith('.mp4') else b'QA')
        row={'id':identity,'status':'ready','sha256':hashlib.sha256(content).hexdigest()}
        with patch.object(videos,'_validate_metadata',return_value=240) as verify:
            for _ in range(2):videos._ready(root,{},row)[0].close()
            self.assertEqual(verify.call_count,1)
            (root/names[1]).write_bytes(b'changed receipt')
            videos._ready(root,{},row)[0].close();self.assertEqual(verify.call_count,2)
            (root/names[2]).unlink()
            with self.assertRaises(videos.NotReady):videos._ready(root,{},row)
    def test_clock_group_commit_keeps_auth_failure_isolated_and_rolls_back_failed_commit(self):
        from backend import practice_exports as practice,clock_batch
        with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 3")]
        with patch.object(practice,'pool',return_value=ids):exam=self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':'clock-batch-case'})['exam']
        self.client.call('practice-sessions/main/'+exam['id']+'/resume',{})
        def packet(csrf):
            headers={**self.client.headers,'X-CSRF-Token':csrf,'Content-Length':'2','Content-Type':'application/json'}
            return {'type':'http','method':'POST','path':'/api/v1/practice-sessions/main/'+exam['id']+'/heartbeat','headers':[(k.lower().encode(),v.encode()) for k,v in headers.items()]},b'{}'
        good,bad=packet(self.client.csrf),packet('invalid')
        result=clock_batch.execute(self.client.server,[good,bad,good]);self.assertEqual([r[0] for r in result],[200,403,200])
        def stored():
            with api.connect(self.path) as db:return tuple(db.execute('SELECT * FROM practice_sessions_v3').fetchone())
        before=stored();real=api.connect
        @contextmanager
        def failed_commit(path,write=False):
            with real(path,write) as db:
                yield db
                if write and not hasattr(path,'connect'):raise sqlite3.OperationalError('QA commit failure')
        with patch.object(api,'connect',failed_commit):
            with self.assertRaises(sqlite3.OperationalError):clock_batch.execute(self.client.server,[good,good])
        self.assertEqual(stored(),before)
    def test_new_group_checkpoint_keeps_sealed_questions_and_reads_legacy_room_unchanged(self):
        from backend import group_question_snapshots as sealed
        from backend.group_games import GroupGames
        questions=[{'id':'qa-pinned','text':'QA','answer':'1','options':['1','2','3','4']}]
        room={'id':'1'*32,'code':'AABBCCDD','mode':'capture_flag','grade':5,'status':'waiting','questions':questions,'players':[]}
        with api.connect(self.path,True) as db:
            raw=sealed.prepare(db,room);payload=sealed.pack(room)
            self.assertNotIn('questions',json.loads(payload));self.assertTrue(raw)
            db.execute('INSERT INTO group_game_rooms VALUES(?,?,?,?,?,?,?)',(room['id'],room['code'],room['mode'],5,'waiting',payload,0));sealed.seal(db,room,raw)
            loaded=GroupGames._load(db,room['id']);self.assertEqual(list(loaded['questions']),questions)
            loaded['status']='playing';GroupGames._save(db,loaded,1)
            self.assertNotIn('questions',json.loads(db.execute('SELECT payload_json FROM group_game_rooms WHERE id=?',(room['id'],)).fetchone()[0]))
            self.assertEqual(db.execute('SELECT payload_json FROM group_question_snapshots_v1').fetchone()[0],raw)
            with self.assertRaises(sqlite3.IntegrityError):db.execute("UPDATE group_question_snapshots_v1 SET payload_json='[]'")
            legacy={**room,'id':'2'*32,'code':'EEFF0011','questions':questions};legacy.pop('questionsHash');legacy.pop('questionCount');old=api.packed(legacy)
            db.execute('INSERT INTO group_game_rooms VALUES(?,?,?,?,?,?,?)',(legacy['id'],legacy['code'],legacy['mode'],5,'waiting',old,0))
            self.assertEqual(GroupGames._load(db,legacy['id'])['questions'],questions)
            self.assertEqual(db.execute('SELECT payload_json FROM group_game_rooms WHERE id=?',(legacy['id'],)).fetchone()[0],old)
    def test_game_bank_cache_never_publishes_rolled_back_source_and_rechecks_revision(self):
        from backend import game_bank_cache as cache,sgk_free_bank as bank
        with api.connect(self.path) as db:
            fixtures=[db.execute('SELECT ? version_id,0 source_level,1 available_week',(n,)).fetchone() for n in (1,2,3)]
        def read(value,write=False):
            with api.connect(self.path,write) as db:
                if not write:db.execute('pragma query_only=on');db.execute('BEGIN')
                with patch.object(bank,'rows',return_value=[value]):return cache.rows(db,5)[0]['version_id']
        self.assertEqual(read(fixtures[0]),1)
        with self.assertRaises(RuntimeError):
            with api.connect(self.path,True) as db:
                db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1')
                with patch.object(bank,'rows',return_value=[fixtures[1]]):self.assertEqual(cache.rows(db,5)[0]['version_id'],2)
                raise RuntimeError('rollback source')
        with api.connect(self.path,True) as db:db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1')
        self.assertEqual(read(fixtures[2]),3)
    def test_game_bank_preparation_rejects_bad_csrf_before_bank_work(self):
        from backend import game_bank_cache as cache,sgk_free_bank as bank
        self.client.path='/api/v1/arena';self.client.headers['X-CSRF-Token']='invalid'
        with patch.object(bank,'rows') as load:
            with self.assertRaises(api.APIError) as error:cache.warm(self.client)
        self.assertEqual(error.exception.status,403);load.assert_not_called()
    def test_batched_freshness_identity_equals_original_for_each_version(self):
        from backend.learning_identity import keys,keys_many
        with api.connect(self.path) as db:
            ids=[r[0] for r in db.execute('SELECT id FROM question_versions ORDER BY id LIMIT 40')]
            batch=keys_many(db,ids)
            self.assertEqual(batch,{vid:keys(db,vid) for vid in ids})
    def test_source_revision_change_does_not_spend_wallet(self):
        from backend.practice_preparation import revision
        from backend.practice_exports import create
        fixtures.PracticeUnlockTests.grant(self,'exam_general',1)
        with api.connect(self.path,True) as db:
            source=revision(db);db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
            with self.assertRaises(api.APIError) as error:create(db,self.session,{'kind':'exam_general','count':10,'requestKey':'stale-prepared-source'},prepared=(source,5,{'':()},{}))
            self.assertEqual(error.exception.status,409)
            self.assertEqual(wallet.snapshot(db,self.session['student_id'])['balances']['exam_general']['remaining'],1)
    def test_asgi_uses_existing_services_and_does_not_leak_internal_files(self):
        app=Application(self.client.server)
        try:
            async def request(route):
                messages=[]
                async def receive():return {'type':'http.request','body':b'','more_body':False}
                async def send(value):messages.append(value)
                await app({'type':'http','method':'GET','path':route,'headers':[(b'host',b'localhost:8765')]},receive,send)
                return messages
            self.assertEqual(asyncio.run(request('/api/health'))[0]['status'],200)
            self.assertEqual(asyncio.run(request('/backend/platform_api.py'))[0]['status'],404)
        finally:app.close()
    def test_short_write_batch_isolates_stale_revision_and_auth_and_failed_commit(self):
        from backend import practice_exports as practice,clock_batch
        from backend import family_accounts as family
        # Use a real selected family capability: revision guards intentionally
        # do not apply to the legacy learner API used by the base fixture.
        with api.connect(self.path,True) as db:
            password=db.execute('SELECT password_hash FROM accounts WHERE id=?',(self.session['account_id'],)).fetchone()[0]
            fid=db.execute("INSERT INTO family_accounts(email,password_hash,registration_key,registration_digest,created_at) VALUES('batch-revision@example.invalid',?,'batch-fixture','fixture',?)",(password,api.stamp())).lastrowid
            db.execute('INSERT INTO family_parent_profiles VALUES(?,?,?,?)',(fid,'Phụ huynh','self_declared',api.stamp()))
            db.execute('INSERT INTO family_children(student_id,family_id,declared_grade,grade_academic_year,actual_birth_year,request_key,request_digest,created_at) VALUES(?,?,?,?,?,?,?,?)',(self.session['student_id'],fid,5,api.academic()[0],self.session['birth_year'],'batch-child','fixture',api.stamp()))
            record=db.execute('SELECT * FROM family_accounts WHERE id=?',(fid,)).fetchone()
            device=family._new_device(self.client,db,record);device=family._rotate(self.client,db,device,'child',self.session['student_id'])
            self.client.headers['Cookie']=self.client.api_headers.pop('Set-Cookie').split(';')[0];self.client.csrf=device['csrf_token'];self.client.headers['X-Family-Context']=device['context']
        with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 3")]
        with patch.object(practice,'pool',return_value=ids):exam=self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':'short-write-batch'})['exam']
        def packet(action,body,csrf=None):
            raw=json.dumps(body).encode();headers={**self.client.headers,'X-CSRF-Token':self.client.csrf if csrf is None else csrf,'Content-Length':str(len(raw)),'Content-Type':'application/json'}
            return {'type':'http','method':'POST','path':'/api/v1/exams/'+exam['id']+'/'+action,'query_string':b'view=mutation' if action=='answers' else b'','headers':[(k.lower().encode(),v.encode()) for k,v in headers.items()]},raw
        revision=exam['revision'];one={'position':1,'answer':exam['questions'][0]['options'][0],'revision':revision};two={'position':2,'answer':exam['questions'][1]['options'][0],'revision':revision+1}
        replies=clock_batch.execute(self.client.server,[packet('answers',one),packet('cursor',{'position':2},'invalid'),packet('answers',{**two,'revision':revision}),packet('cursor',{'position':1}),packet('answers',two)])
        self.assertEqual([r[0] for r in replies],[200,403,409,200,200])
        def stored():
            with api.connect(self.path) as db:
                attempt=api.owned_attempt(db,self.session,int(exam['id']))
                return (tuple(db.execute('SELECT revision FROM family_exam_revisions WHERE attempt_id=?',(attempt['id'],)).fetchone()),[tuple(r) for r in db.execute('SELECT * FROM exam_draft_answers WHERE attempt_id=? ORDER BY position',(attempt['id'],))],attempt['cursor'])
        before=stored();self.assertEqual(before[0],(revision+2,));self.assertEqual(len(before[1]),2);real=api.connect
        @contextmanager
        def failed_commit(path,write=False):
            with real(path,write) as db:
                yield db
                if write and not hasattr(path,'connect'):raise sqlite3.OperationalError('QA commit failure')
        with patch.object(api,'connect',failed_commit):
            with self.assertRaises(sqlite3.OperationalError):clock_batch.execute(self.client.server,[packet('answers',{'position':3,'answer':exam['questions'][2]['options'][0],'revision':revision+2}),packet('cursor',{'position':0})])
        self.assertEqual(stored(),before)
    def test_short_batch_never_routes_game_export_submit_or_full_exam_view(self):
        from backend.clock_batch import eligible
        for path in ('/api/v1/arena','/api/v1/boss/answer','/api/v1/group-games/rooms','/api/v1/practice-exports','/api/v1/exams/12/submit','/api/v1/exams/12/answers','/api/v1/school-exams/attempts/'+'a'*32+'/save'):
            self.assertFalse(eligible({'method':'POST','path':path}))
        for scope in ({'method':'POST','path':'/api/v1/exams/12/answers','query_string':b'view=mutation&view=full'},{'method':'GET','path':'/api/v1/exams/12/cursor'}):self.assertFalse(eligible(scope))
        self.assertTrue(eligible({'method':'POST','path':'/api/v1/exams/12/answers','query_string':b'view=mutation'}))
    def _submission_exam(self,key):
        from backend import practice_exports as practice
        from backend.game_read_pool import GameReadPool
        self.client.server.review_reads=GameReadPool(self.path,size=2);self.addCleanup(self.client.server.review_reads.close)
        with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 3")]
        with patch.object(practice,'pool',return_value=ids):return self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':key})['exam']
    def test_submit_review_runs_after_commit_without_writer_and_replays_once(self):
        exam=self._submission_exam('submission-read-view');self.client.call('exams/'+exam['id']+'/answers',{'position':1,'answer':exam['questions'][0]['options'][0]})
        real=api.exam_view
        def review(db,attempt):
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],1)
            with closing(sqlite3.connect(self.path,timeout=.1)) as other:
                other.execute('BEGIN IMMEDIATE');other.rollback()
            return real(db,attempt)
        with patch.object(api,'exam_view',review):result=self.client.call('exams/'+exam['id']+'/submit',{})['exam']
        self.assertTrue(result['submittedAt']);self.assertEqual(len(result['questions']),3)
        self.assertEqual(self.client.call('exams/'+exam['id']+'/submit',{})['exam'],result)
        with api.connect(self.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM exam_answers WHERE exam_id=?',(int(exam['id']),)).fetchone()[0],3)
    def test_submit_failed_commit_rolls_back_and_revocation_after_review_blocks_payload(self):
        exam=self._submission_exam('submission-rollback');real_connect=api.connect
        @contextmanager
        def failed_commit(path,write=False):
            with real_connect(path,write) as db:
                yield db
                if write:raise sqlite3.OperationalError('QA submission commit failure')
        with patch.object(api,'connect',failed_commit):
            with self.assertRaises(sqlite3.OperationalError):self.client.call('exams/'+exam['id']+'/submit',{})
        with api.connect(self.path) as db:
            self.assertEqual(api.owned_attempt(db,self.session,int(exam['id']))['status'],'in_progress')
            self.assertEqual(db.execute('SELECT count(*) FROM exam_answers WHERE exam_id=?',(int(exam['id']),)).fetchone()[0],0)
        real_view=api.exam_view
        def revoke(db,attempt):
            result=real_view(db,attempt)
            with real_connect(self.path,True) as other:other.execute('DELETE FROM auth_sessions WHERE account_id=?',(self.session['account_id'],))
            return result
        with patch.object(api,'exam_view',revoke):
            with self.assertRaises(api.APIError) as error:self.client.call('exams/'+exam['id']+'/submit',{})
        self.assertEqual(error.exception.status,403)
        with api.connect(self.path) as db:
            self.assertEqual(api.owned_attempt(db,self.session,int(exam['id']))['status'],'submitted')
            self.assertEqual(db.execute('SELECT count(*) FROM exam_answers WHERE exam_id=?',(int(exam['id']),)).fetchone()[0],3)
