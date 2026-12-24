"""Portable legacy SQL metadata/trigger/packaging contracts, synthetic only."""
import ast,copy,hashlib,importlib.util,json,sqlite3,sys,types,unittest,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'cloudflare/legacy_selective';MODULES=PACKAGE/'modules';REFERENCE=PACKAGE/'reference.py';OLD=ROOT
def typed(db, tables):
    return {n: sorted((hashlib.sha256(json.dumps([[type(v).__name__, v.hex() if isinstance(v, bytes) else v] for v in row], ensure_ascii=False, separators=(',', ':')).encode()).hexdigest() for row in db.execute('SELECT *FROM "' + n + '"'))) for n in tables}
class GroupFacts(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        text = REFERENCE.read_text()
        node = next((n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == 'exists'))
        package = types.ModuleType('legacy_group_fixture')
        package.__path__ = []
        dependency = types.ModuleType('legacy_group_fixture.study_retake')
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<existing-legacy-exists>', 'exec'), dependency.__dict__)
        sys.modules[package.__name__] = package
        sys.modules[dependency.__name__] = dependency
        cls.facts = types.ModuleType('legacy_group_fixture.group_game_results')
        cls.facts.__package__ = package.__name__
        exec(compile((MODULES / 'backend/group_game_results.py').read_text(), '<prepared-legacy-facts>', 'exec'), cls.facts.__dict__)

    @classmethod
    def tearDownClass(cls):
        for key in ('legacy_group_fixture', 'legacy_group_fixture.study_retake'):
            sys.modules.pop(key, None)

    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript("CREATE TABLE students(id INTEGER PRIMARY KEY);INSERT INTO students VALUES(1),(2),(3);CREATE TABLE preserved(id INTEGER PRIMARY KEY,payload BLOB,rights TEXT,balance INTEGER);INSERT INTO preserved VALUES(1,X'0001ff','VIP+',37);")
        self.db.executescript((OLD / 'backend/migrations/0021_group_games.sql').read_text())

    def room(self, identity, sid=1, winner=1, **extra):
        payload = {'players': [{'studentId': sid, 'forfeited': False}], 'winnerId': winner, **extra}
        self.db.execute('INSERT INTO group_game_rooms VALUES(?,?,?,5,?,?,?)', (identity, 'CODE-' + identity, 'capture_flag', 'finished', json.dumps(payload), 1))

    def install(self):
        self.db.executescript((MODULES / 'backend/migrations/0102_group_game_results_v1.sql').read_text())

    def prepare(self):
        while not self.facts.backfill(self.db, limit=4)['complete']:
            pass
        self.db.execute('UPDATE group_game_result_work_v1 SET enabled=1 WHERE id=1')

    def test_global_foreign_rooms_and_current_db_legacy_rollback(self):
        self.room('own', winner=None)
        for i in range(1000):
            self.room('foreign-' + str(i), 2, 2)
        tables = ['students', 'preserved', 'group_game_rooms', 'group_game_requests', 'group_game_rewards']
        before = typed(self.db, tables)
        old = self.facts.legacy_counts(self.db, 1)
        self.install()
        self.assertEqual(self.facts.counts(self.db, 1), old)
        self.prepare()
        self.assertEqual(self.facts.counts(self.db, 1), old)
        self.assertEqual(before, typed(self.db, tables))
        self.room('new-write', 1, 1)
        self.assertEqual(self.facts.counts(self.db, 1), self.facts.legacy_counts(self.db, 1))
        self.assertEqual(self.facts.counts(self.db, 1), {'wins': 1, 'losses': 0, 'draws': 1})
        self.assertFalse(list(self.db.execute('PRAGMA foreign_key_check')))

    def test_update_rollback_and_noop_do_not_lose_facts(self):
        self.room('r')
        self.install()
        self.prepare()
        self.db.commit()
        before = typed(self.db, ['group_game_rooms', 'group_game_results_v1', 'group_game_result_work_v1', 'preserved'])
        self.db.execute("UPDATE group_game_rooms SET payload_json=payload_json WHERE id='r'")
        self.db.commit()
        self.assertEqual(before, typed(self.db, list(before)))
        self.db.execute('BEGIN')
        self.db.execute("UPDATE group_game_rooms SET status='cancelled'WHERE id='r'")
        self.assertEqual(self.facts.counts(self.db, 1), {'wins': 0, 'losses': 0, 'draws': 0})
        self.db.rollback()
        self.assertEqual(before, typed(self.db, list(before)))

    def test_first_numeric_player_and_truthiness_match_golden_reader(self):
        rows = [({'studentId': True, 'forfeited': False}, True), ({'studentId': 1.0, 'forfeited': 'x'}, None), ({'studentId': '1', 'forfeited': False}, 1), ({'studentId': 1, 'forfeited': []}, None), ({'studentId': 1, 'forfeited': {}}, None), ({'studentId': 1, 'forfeited': [0]}, None)]
        for i, (player, winner) in enumerate(rows):
            self.room('v' + str(i), players=[player, {'studentId': 1, 'forfeited': True}], winnerId=winner)
        old = self.facts.legacy_counts(self.db, 1)
        self.install()
        self.prepare()
        self.assertEqual(self.facts.counts(self.db, 1), old)

class CatalogueBatch(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        old = REFERENCE.read_text().replace('def old_catalogue(db):','def load(db):')
        new = (MODULES / 'backend/school_catalogue.py').read_text()

        def only_load(text):
            node = next((n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == 'load'))
            space = {'json': json}
            exec(compile(ast.Module(body=[node], type_ignores=[]), '<catalogue-load>', 'exec'), space)
            return space['load']
        cls.old = staticmethod(only_load(old))
        cls.new = staticmethod(only_load(new))

    def database(self, n):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        db.executescript('CREATE TABLE school_exam_attempts(id TEXT PRIMARY KEY,submitted_at TEXT);')
        db.executescript((OLD / 'backend/migrations/0051_school_question_data.sql').read_text())
        q = ('shared', 1, 'Câu chung', json.dumps([{'type': 'text', 'text': 'Nguồn giả\nUnicode Toán'}]), 'typed', '[]', '{"mode":"auto","expected":"6"}', '{"answer":"6","steps":[]}', '{"synthetic":true}')
        db.execute('INSERT INTO school_question_versions VALUES(?,?,?,?,?,?,?,?,?)', q)
        for i in range(n):
            key = 'p' + str(i)
            identity = key + '-r1'
            payload = {'id': key, 'title': 'Đề giả ' + str(i), 'kind': 'official'}
            db.execute("INSERT INTO school_paper_versions VALUES(?,?,1,'official','fake',2026,?,?)", (identity, key, json.dumps(payload), 'f' * 64))
            if i % 7:
                db.execute("INSERT INTO school_paper_items VALUES(?,1,'shared')", (identity,))
        return db

    def test_chunk_boundaries_full_dto_order_and_zero_writes(self):
        for n in (0, 1, 4, 5, 6, 9, 10, 11, 95, 96, 97, 192, 1000):
            with self.subTest(n=n):
                db = self.database(n)
                before = typed(db, ['school_paper_versions', 'school_question_versions', 'school_paper_items'])
                expected = self.old(db)
                trace = []
                db.set_trace_callback(trace.append)
                actual = self.new(db)
                db.set_trace_callback(None)
                self.assertEqual(expected, actual)
                self.assertEqual(sum((s.lstrip().upper().startswith('SELECT') for s in trace)), 1 + (n + 4) // 5)
                self.assertEqual(before, typed(db, list(before)))

    def test_shared_questions_are_not_shared_mutable_objects(self):
        result = self.new(self.database(4))
        qs = [p['questions'][0] for p in result if p['questions']]
        qs[0]['options'].append('mutated')
        self.assertEqual(qs[1]['options'], [])

    def test_latest_revision_and_item_position_keep_old_versions_unchanged(self):
        db = self.database(3)
        db.execute('INSERT INTO school_question_versions VALUES(\'new\',2,\'Câu mới\',\'[{"text":"Dữ liệu giả mới"}]\',\'typed\',\'[]\',\'{}\',\'{"answer":"6"}\',\'{}\')')
        db.execute('INSERT INTO school_paper_versions VALUES(\'p1-r2\',\'p1\',2,\'official\',\'fake\',2026,\'{"id":"p1","title":"Bản mới"}\',?)', ('e' * 64,))
        db.execute("INSERT INTO school_paper_items VALUES('p1-r2',9,'new')")
        db.execute("INSERT INTO school_paper_items VALUES('p1-r2',2,'shared')")
        before = typed(db, ['school_paper_versions', 'school_question_versions', 'school_paper_items'])
        actual = self.new(db)
        self.assertEqual(actual, self.old(db))
        paper = next((p for p in actual if p['id'] == 'p1'))
        self.assertEqual(paper['paperVersionId'], 'p1-r2')
        self.assertEqual([q['id'] for q in paper['questions']], ['shared', 'new'])
        self.assertEqual(before, typed(db, list(before)))

class ClassRecords(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        tree = ast.parse(REFERENCE.read_text())
        names = {'attendance_rows', 'score_rows', 'submission_metadata', 'session_submissions'}
        nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
        space = {}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), '<old-zoom-metadata-readers>', 'exec'), space)
        cls.old = space
        prepared = (MODULES / 'backend/legacy_class_records.py').read_text()
        node = next((n for n in ast.parse(prepared).body if isinstance(n, ast.FunctionDef) and n.name == 'populate'))
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<prepared-class-batch>', 'exec'), space)
        cls.populate = staticmethod(space['populate'])

    def test_old_metadata_dto_order_and_foreign_scope_at_chunk_boundaries(self):
        for n in (0, 1, 39, 40, 41, 150):
            with self.subTest(sessions=n):
                db = sqlite3.connect(':memory:')
                db.row_factory = sqlite3.Row
                self.addCleanup(db.close)
                db.executescript('CREATE TABLE class_assignments(id INTEGER PRIMARY KEY,session_id INTEGER,title TEXT,kind TEXT,document_url TEXT);\nCREATE TABLE class_attendance(session_id INTEGER,student_id INTEGER,status TEXT,PRIMARY KEY(session_id,student_id));\nCREATE TABLE class_session_comments(session_id INTEGER,student_id INTEGER,comment TEXT,PRIMARY KEY(session_id,student_id));\nCREATE TABLE class_scores(assignment_id INTEGER,student_id INTEGER,score REAL,PRIMARY KEY(assignment_id,student_id));\nCREATE TABLE class_assignment_comments(assignment_id INTEGER,student_id INTEGER,comment TEXT,PRIMARY KEY(assignment_id,student_id));\nCREATE TABLE class_submissions(id INTEGER PRIMARY KEY AUTOINCREMENT,assignment_id INTEGER,student_id INTEGER,filename TEXT,mime_type TEXT,size INTEGER,content BLOB,digest TEXT,submitted_at TEXT);\nCREATE INDEX class_submissions_latest ON class_submissions(assignment_id,student_id,id DESC);')
                sessions = [{'id': 17 * i + 1, 'title': 'Buổi giả ' + str(i)} for i in reversed(range(n))]
                for sid in [s['id'] for s in sessions] + [999999]:
                    for student in (3, 1):
                        db.execute('INSERT INTO class_attendance VALUES(?,?,?)', (sid, student, 'charged' if student == 1 else 'free'))
                    for student in (2, 1):
                        db.execute('INSERT INTO class_session_comments VALUES(?,?,?)', (sid, student, 'Nhận xét giả ' + str(student)))
                    for k in (2, 0, 1):
                        aid = sid * 7 + k
                        db.execute('INSERT INTO class_assignments VALUES(?,?,?,?,?)', (aid, sid, 'Bài giả ' + str(k), 'homework', ''))
                        for student in (3, 1):
                            db.execute('INSERT INTO class_scores VALUES(?,?,?)', (aid, student, 8.5 if student == 1 else 9.0))
                        for student in (2, 1):
                            db.execute('INSERT INTO class_assignment_comments VALUES(?,?,?)', (aid, student, 'Điểm giả ' + str(student)))
                        for student in (3, 1):
                            for version in (1, 2):
                                db.execute('INSERT INTO class_submissions(assignment_id,student_id,filename,mime_type,size,content,digest,submitted_at)VALUES(?,?,?,?,?,?,?,?)', (aid, student, 'fake-' + str(version) + '.pdf', 'application/pdf', 2, b'\x00\xff', 'f' * 64, '2026-12-21T00:00:00Z'))
                tables = ['class_assignments', 'class_attendance', 'class_session_comments', 'class_scores', 'class_assignment_comments', 'class_submissions']
                before = typed(db, tables)
                expected = copy.deepcopy(sessions)
                for row in expected:
                    sid = row['id']
                    row['assignments'] = [dict(r) for r in db.execute('SELECT *FROM class_assignments WHERE session_id=?ORDER BY id', (sid,))]
                    row['attendance'] = self.old['attendance_rows'](db, sid)
                    row['scores'] = self.old['score_rows'](db, sid)
                    row['submissions'] = self.old['session_submissions'](db, sid)
                actual = copy.deepcopy(sessions)
                trace = []
                db.set_trace_callback(trace.append)
                self.populate(db, actual)
                db.set_trace_callback(None)
                for result, wanted in zip(actual, expected):
                    for field in ('assignments', 'attendance', 'scores', 'submissions'):
                        self.assertEqual(result[field], wanted[field], (n, result['id'], field))
                self.assertEqual(actual, expected)
                self.assertEqual(before, typed(db, tables))
                self.assertEqual(sum((q.lstrip().upper().startswith('SELECT') for q in trace)), 4 * ((n + 39) // 40))
                self.assertTrue(all((assignment['session_id'] != 999999 for row in actual for assignment in row['assignments'])))

class HistoryOrder(unittest.TestCase):

    def test_timestamp_ties_dto_order_and_additive_index_only(self):
        for n in (0, 1, 30, 31, 1000):
            with self.subTest(n=n):
                db = sqlite3.connect(':memory:')
                self.addCleanup(db.close)
                db.executescript('CREATE TABLE students(id INTEGER PRIMARY KEY);INSERT INTO students VALUES(1),(2);')
                db.executescript((OLD / 'backend/migrations/0049_school_exam_pilot.sql').read_text())
                for sid in (1, 2):
                    for i in range(n):
                        identity = str(sid) + '-' + format(i * 7919 % 10000000, '08d')
                        db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at)VALUES(?,?,?,?,?,?,?,?)', (identity, sid, 'req-' + str(i), 'fake', '{"title":"Đề giả"}', '[]', '2026-12-21T00:00:00Z', '2026-12-22T00:00:00Z'))
                query = 'SELECT * FROM school_exam_attempts WHERE student_id=? ORDER BY created_at DESC,id DESC LIMIT 30'
                before = typed(db, ['school_exam_attempts'])
                expected = list(db.execute(query, (1,)))
                db.executescript((MODULES / 'backend/migrations/0110_legacy_school_history_page_v1.sql').read_text())
                self.assertEqual(expected, list(db.execute(query, (1,))))
                self.assertEqual(before, typed(db, ['school_exam_attempts']))
                plans = [r[3] for r in db.execute('EXPLAIN QUERY PLAN ' + query, (1,))]
                self.assertFalse(any(('TEMP B-TREE' in p for p in plans)), plans)
                self.assertTrue(any(('legacy_school_history_owner_page_v1' in p for p in plans)), plans)
                self.assertTrue(db.execute("SELECT 1 FROM sqlite_master WHERE name='school_exam_owner'").fetchone())

class PointReaderContract(unittest.TestCase):
    def test_selected_single_host_preserves_live_policy_shortcuts_without_probe_SQL(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        source=(MODULES/'backend/arena_candidate_reads.py').read_text(encoding='utf-8')
        node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef)and n.name=='candidate_view')
        batch=Mock(side_effect=AssertionError('Single-host policy must not preload unrelated metadata'))
        space={'os':SimpleNamespace(environ={'MAM_TOAN_ARENA_READ_BATCH_V1':'1','MAM_TOAN_ARENA_CANDIDATES_V2':'1'}),'MAX_OCCUPANTS':1000,'CandidateReads':batch}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<actual-point-reader>','exec'),space)
        db=SimpleNamespace(in_transaction=True,transaction_revision=1,stats={'invalidations':0},execute=Mock(side_effect=AssertionError('Point routing must execute zero preliminary SQL')))
        room={'id':'synthetic-point','code':'SYNONE','difficulty':0,'scope':'weekly','public':True,'players':{'host':{'accountId':7}}}
        self.assertIs(space['candidate_view'](db,[room]),db)
        db.execute.assert_not_called();batch.assert_not_called()

class InternalShortcutContract(unittest.TestCase):
    def test_skipped_paid_rows_fall_through_live_after_entitlement_expiry(self):
        from types import SimpleNamespace
        from datetime import datetime,timezone
        source=(MODULES/'backend/arena_candidate_reads.py').read_text()
        tree=ast.parse(source);tree.body=[n for n in tree.body if not isinstance(n,ast.ImportFrom)or n.level==0]
        api=SimpleNamespace(time=SimpleNamespace(time=lambda:0),now=lambda:datetime(2026,12,22,tzinfo=timezone.utc),VN=timezone.utc,stamp=lambda:'2026-12-22T00:00:00Z',packed=json.dumps)
        ns={'api':api};exec(compile(tree,'<actual-candidate-module>','exec'),ns)
        raw=sqlite3.connect(':memory:');self.addCleanup(raw.close);raw.row_factory=sqlite3.Row
        raw.executescript("CREATE TABLE students(id INTEGER,account_id INTEGER);CREATE TABLE game_claims(student_id INTEGER,claim_id TEXT,game TEXT,play_mode TEXT,room_id TEXT,expires_at INTEGER);CREATE TABLE arena_discipline_events(student_id INTEGER,occurred_at REAL,is_strike INTEGER,cooldown_until REAL,kind TEXT);CREATE TABLE daily_usage(student_id INTEGER,day TEXT,category TEXT,request_key TEXT);CREATE TABLE access_entitlements(account_id INTEGER,starts_at TEXT,ends_at TEXT);CREATE TABLE child_referral_periods(account_id INTEGER,tier TEXT,starts_at TEXT,ends_at TEXT);CREATE TABLE accounts(id INTEGER,vip_plus_expires_at TEXT,vip_expires_at TEXT);CREATE TABLE system_settings(name TEXT,value_json TEXT,revision INTEGER);INSERT INTO system_settings VALUES('platform','{}',1);")
        for aid in(1,2):
            raw.execute('INSERT INTO students VALUES(?,?)',(aid+10,aid));raw.execute('INSERT INTO accounts VALUES(?,?,?)',(aid,'2099-01-01T00:00:00Z',None));raw.execute('INSERT INTO access_entitlements VALUES(?,?,?)',(aid,'2026-01-01T00:00:00Z','2027-01-01T00:00:00Z'))
        class DB:
            in_transaction=True;transaction_revision=1;stats={'invalidations':0}
            def execute(self,*a):return raw.execute(*a)
        db=DB();rooms=[{'id':str(aid),'players':{str(aid):{'accountId':aid}}}for aid in(1,2)]
        view=ns['CandidateReads'](db,rooms)
        self.assertEqual(view.paid_aids,set())
        # Original resolver's second timestamp can cross the cached entitlement.
        at='2028-01-01T00:00:00Z'
        self.assertIsNone(view.execute('SELECT 1 FROM access_entitlements WHERE account_id=? AND starts_at<=? AND (ends_at IS NULL OR ends_at>?)',(1,at,at)).fetchone())
        self.assertEqual(view.execute('SELECT vip_plus_expires_at FROM accounts WHERE id=?',(1,)).fetchone()[0],'2099-01-01T00:00:00Z')
        view.execute("UPDATE accounts SET vip_plus_expires_at=NULL WHERE id=1")
        self.assertFalse(view.valid)
        self.assertIsNone(view.execute('SELECT vip_plus_expires_at FROM accounts WHERE id=?',(1,)).fetchone()[0])

class PackageContracts(unittest.TestCase):
    def test_exact_reviewed_scope_and_every_module_digest(self):
        manifest=json.loads((PACKAGE/'patch.json').read_text());entries={**manifest['changed'],**manifest['added']}
        self.assertEqual((len(manifest['changed']),len(manifest['added'])),(9,13))
        self.assertEqual({p.relative_to(MODULES).as_posix()for p in MODULES.rglob('*')if p.is_file()},set(entries))
        for name,digest in entries.items():
            self.assertEqual(hashlib.sha256((MODULES/name).read_bytes()).hexdigest(),digest)
            self.assertIn(Path(name).suffix,('.py','.sql'))
            if name.endswith('.py'):ast.parse((MODULES/name).read_text(encoding='utf-8'))
    def test_builder_rejects_wrong_or_nested_baseline_before_writing(self):
        spec=importlib.util.spec_from_file_location('legacy_selective_builder_contract',PACKAGE/'build.py');builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
        work=ROOT/'work/legacy-selective-ci';work.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work)as temp:
            source=Path(temp)/'base';source.mkdir();(source/'fake.py').write_text('pass')
            output=Path(temp)/'out'
            with self.assertRaises(ValueError):builder.apply(source,output)
            self.assertFalse(output.exists())
            with self.assertRaises(ValueError):builder.apply(source,source/'inside')
            self.assertFalse((source/'inside').exists())

if __name__=="__main__":unittest.main()
