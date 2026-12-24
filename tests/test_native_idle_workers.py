"""Idle hints never authorize work; exercise real SQLite and writer rechecks."""
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from backend import background_workers as workers, platform_api as api
from backend import practice_ai as ai, mail_delivery as mail
from backend.database import initialize


class IdleWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = Path(__file__).resolve().parents[1] / 'work' / 'idle-worker-tests'
        cls.scratch.mkdir(parents=True, exist_ok=True)
        cls.template_dir = tempfile.TemporaryDirectory(dir=cls.scratch)
        cls.template = Path(cls.template_dir.name) / 'template.sqlite3'
        initialize(cls.template)

    @classmethod
    def tearDownClass(cls):
        cls.template_dir.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=self.scratch)
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'idle.sqlite3'
        with closing(sqlite3.connect(self.template)) as left, closing(sqlite3.connect(self.path)) as right:
            left.backup(right)
        self.reader = workers.ReadLease(self.path)
        self.addCleanup(self.reader.close)
        with api.connect(self.path, True) as db:
            self.sid = db.execute("INSERT INTO students(student_code,full_name,grade_level)VALUES('idle-qa','Bạn QA',5)").lastrowid
            self.family = db.execute("INSERT INTO family_accounts(email,password_hash,registration_key,registration_digest,created_at)VALUES('idle-qa@example.test','not-used-by-auth','idle-qa','fake-only',?)", (api.stamp(),)).lastrowid
            db.execute('UPDATE practice_history_work_v2 SET phase=2,ready=1,enabled=1,next_due_ms=NULL WHERE id=1')
            db.execute('DELETE FROM student_journey_dirty')

    def read(self, fn, *args):
        with self.reader.connect() as db:
            return fn(db, *args)

    def job(self, state='queued', updated='2026-12-22T00:00:00Z'):
        with api.connect(self.path, True) as db:
            db.execute("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at)VALUES('job-qa','school','attempt-qa',?,1,'q-qa','{}','Bài giả',?,?,?)", (self.sid, state, updated, updated))

    def letter(self, kind='reset', state='queued', next_at='2026-01-01T00:00:00Z'):
        with api.connect(self.path, True) as db:
            db.execute("INSERT INTO mail_outbox(id,event_key,kind,family_id,recipient,ref,state,created_at,expires_at,next_at)VALUES('letter-qa','event-qa',?,?,'idle-qa@example.test','{}',?,'2026-01-01T00:00:00Z','2099-01-01T00:00:00Z',?)", (kind, self.family, state, next_at))

    def test_empty_hints_are_false_and_reader_is_query_only(self):
        with self.reader.connect() as db:
            self.assertTrue(db.execute('PRAGMA query_only').fetchone()[0])
            for fn in (workers.ai_hint, workers.mail_hint, workers.history_hint, workers.journey_hint):
                self.assertFalse(fn(db), fn.__name__)
            self.assertFalse(workers.boss_hint(db, int(time.time())))
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("UPDATE students SET full_name='Must not change'")

    def test_read_lease_reuses_connection_and_starts_fresh_snapshot(self):
        with self.reader.connect() as db:
            first = db.db
            self.assertEqual(db.execute('SELECT full_name FROM students WHERE id=?', (self.sid,)).fetchone()[0], 'Bạn QA')
        with api.connect(self.path, True) as db:
            db.execute("UPDATE students SET full_name='Tên mới QA'WHERE id=?", (self.sid,))
        with self.reader.connect() as db:
            self.assertIs(db.db, first)
            self.assertEqual(db.execute('SELECT full_name FROM students WHERE id=?', (self.sid,)).fetchone()[0], 'Tên mới QA')

    def test_storage_objects_and_memory_never_select_native_path(self):
        with patch.dict(os.environ, {'MAM_TOAN_IDLE_WORKERS_V1': '1'}):
            self.assertTrue(workers.selected(self.path))
            self.assertFalse(workers.selected(':memory:'))
            self.assertFalse(workers.selected('file:test?mode=memory'))
            self.assertFalse(workers.selected(object()))
        with patch.dict(os.environ, {'MAM_TOAN_IDLE_WORKERS_V1': '0'}):
            self.assertFalse(workers.selected(self.path))

    def test_queued_ai_is_a_hint_without_claim_or_provider_call(self):
        self.job()
        with patch.object(ai.provider, 'grade', side_effect=AssertionError('paid call')):
            self.assertTrue(self.read(workers.ai_hint))
        with api.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT state FROM practice_ai_jobs').fetchone()[0], 'queued')
            self.assertEqual(db.execute('SELECT count(*)FROM ai_calls').fetchone()[0], 0)

    def test_running_ai_stale_boundary_and_partial_index(self):
        self.job('running', '2026-12-22T00:00:00Z')
        at = datetime(2026, 12, 22, 0, 3, tzinfo=timezone.utc)
        self.assertFalse(self.read(workers.ai_hint, at))
        self.assertTrue(self.read(workers.ai_hint, at.replace(second=1)))
        with self.reader.connect() as db:
            plan = list(db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM practice_ai_jobs WHERE state='running'AND updated_at<?LIMIT 1", ('2026-12-22T00:00:01Z',)))
        self.assertTrue(any('practice_ai_running_updated_v1' in str(tuple(row)) for row in plan), plan)

    def test_superseded_queued_generation_does_not_wake_writer(self):
        self.job()
        with api.connect(self.path, True) as db:
            db.execute("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at,generation)VALUES('job-qa-new','school','attempt-qa',?,1,'q-qa','{}','Bài giả','done',?,?,2)", (self.sid, api.stamp(), api.stamp()))
        self.assertFalse(self.read(workers.ai_hint))

    def test_ai_freeze_rechecked_in_writer_before_stale_recovery(self):
        self.job('running', '2020-01-01T00:00:00Z')
        with patch.object(ai.provider, 'grade', side_effect=AssertionError('paid call')):
            self.assertFalse(ai.step(self.path, frozen=lambda: True))
        with api.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT state FROM practice_ai_jobs').fetchone()[0], 'running')

    def test_reset_is_due_outside_report_window(self):
        self.letter()
        self.assertTrue(self.read(workers.mail_hint, datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc)))

    def test_report_requires_enabled_delivery_window(self):
        self.letter('report')
        at = datetime(2026, 12, 21, 23, 45, tzinfo=timezone.utc)
        self.assertFalse(self.read(workers.mail_hint, at))
        with api.connect(self.path, True) as db:
            db.execute('UPDATE mail_settings SET reports_enabled=1 WHERE id=1')
        self.assertTrue(self.read(workers.mail_hint, at))
        self.assertFalse(self.read(workers.mail_hint, at.replace(minute=39)))
        self.assertFalse(self.read(workers.mail_hint, at.replace(minute=55)))

    def test_future_mail_and_unknown_result_are_not_resent(self):
        self.letter(next_at='2099-01-01T00:00:00Z')
        self.assertFalse(self.read(workers.mail_hint))
        with api.connect(self.path, True) as db:
            db.execute("UPDATE mail_outbox SET state='unknown',next_at='2020-01-01T00:00:00Z'")
        self.assertFalse(self.read(workers.mail_hint))

    def test_interrupted_mail_waits_for_existing_lease(self):
        self.letter(state='sending')
        self.assertTrue(self.read(workers.mail_hint))
        with api.connect(self.path, True) as db:
            db.execute("UPDATE mail_settings SET sender_until='2099-01-01T00:00:00Z'WHERE id=1")
        self.assertFalse(self.read(workers.mail_hint))

    def test_mail_freeze_after_writer_wait_never_takes_lease_or_usage(self):
        self.letter()
        with patch.object(mail, 'configuration', return_value={'available': True, 'provider': 'resend'}), patch.object(mail, 'Resend', side_effect=AssertionError('usage should not run')):
            self.assertFalse(mail.run_once(self.path, frozen=unittest.mock.Mock(side_effect=[False, True])))
        with api.connect(self.path) as db:
            row = db.execute('SELECT sender_claim,sender_until,last_tick FROM mail_settings').fetchone()
            self.assertEqual(tuple(row), (None, None, None))
            self.assertEqual(db.execute('SELECT state FROM mail_outbox').fetchone()[0], 'queued')

    def test_history_rechecks_current_due_instead_of_caching_false(self):
        self.assertFalse(self.read(workers.history_hint, 1000))
        with api.connect(self.path, True) as db:
            db.execute('UPDATE practice_history_work_v2 SET next_due_ms=1000 WHERE id=1')
        self.assertFalse(self.read(workers.history_hint, 999))
        self.assertTrue(self.read(workers.history_hint, 1000))

    def test_journey_policy_rollover_is_not_hidden_by_empty_queue(self):
        with api.connect(self.path, True) as db:
            db.execute('UPDATE journey_control_v3 SET enabled=1,capture_enabled=1,processing_enabled=1,academic_year=0 WHERE id=1')
        self.assertTrue(self.read(workers.journey_hint))
        with api.connect(self.path, True) as db:
            db.execute('UPDATE journey_control_v3 SET academic_year=?WHERE id=1', (api.academic()[0],))
        self.assertFalse(self.read(workers.journey_hint))

    def test_journey_pending_respects_backoff_and_processing_switch(self):
        from backend import journey_source_work as source
        with api.connect(self.path, True) as db:
            db.execute('UPDATE journey_control_v3 SET enabled=1,capture_enabled=1,processing_enabled=1,academic_year=?WHERE id=1', (api.academic()[0],))
            source.ensure(db, self.sid)
        self.assertTrue(self.read(workers.journey_hint))
        with api.connect(self.path, True) as db:
            db.execute('UPDATE journey_build_v3 SET next_due_ms=9223372036854775807')
        self.assertFalse(self.read(workers.journey_hint))
        with api.connect(self.path, True) as db:
            db.execute('UPDATE journey_build_v3 SET next_due_ms=0')
            db.execute('UPDATE journey_control_v3 SET processing_enabled=0 WHERE id=1')
        self.assertFalse(self.read(workers.journey_hint))

    def test_metadata_freeze_cannot_mark_incomplete_preparation_as_done(self):
        from backend import public_metadata as metadata
        state = {'frozen': False, 'calls': 0}
        def warm(path, **kwargs):
            state['calls'] += 1
            state['frozen'] = True
        def capture(path, name, job, initial_delay, action, frozen, **kwargs):
            return action
        with patch.object(workers, 'launch', side_effect=capture), patch.object(metadata, 'warm', side_effect=warm):
            action = workers.start_metadata(self.path, lambda: state['frozen'])
            action(self.reader)
            state['frozen'] = False
            action(self.reader)
        self.assertEqual(state['calls'], 2)

    def test_empty_mail_never_fetches_quota_but_still_prepares_due_reports(self):
        from backend import mail_reports
        def capture(path, name, job, initial_delay, action, frozen, **kwargs):
            return action
        with patch.object(workers, 'launch', side_effect=capture), patch.object(mail, 'configuration', return_value={'available': True}), patch.object(mail_reports, 'prepare_due') as prepare, patch.object(mail, 'run_once', side_effect=AssertionError('empty usage')):
            action = workers.start_mail(self.path, lambda: False, None)
            self.assertEqual(action(self.reader), 15)
            prepare.assert_called_once_with(self.path, runtime=None)

    def test_real_thread_stops_and_closes_its_pool(self):
        leases = []
        lease_type = workers.ReadLease
        def make(path):
            reader = lease_type(path)
            leases.append(reader)
            return reader
        with patch.object(workers, 'ReadLease', side_effect=make):
            thread, stop = workers.start_boss(self.path, lambda: False, .01)
            try:
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline and (not leases or leases[0].pool is None):
                    time.sleep(.005)
                self.assertTrue(leases)
                pool = leases[0].pool
                self.assertIsNotNone(pool)
            finally:
                stop.set()
                thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(pool.closed)
        self.assertIsNone(leases[0].pool)


if __name__ == '__main__':
    unittest.main()
