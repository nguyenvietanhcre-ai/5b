"""Native idle preflights; authoritative work still rechecks inside its writer."""
import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import platform_api as api
from .game_read_pool import GameReadPool
from .sql_metrics import NATIVE, scope


def selected(path):
    return (os.environ.get('MAM_TOAN_IDLE_WORKERS_V1') == '1'
            and isinstance(path, (str, Path)) and str(path) != ':memory:'
            and not str(path).startswith('file:'))


class ReadLease:
    """One worker owns one pool; every borrow has a new query-only snapshot."""

    def __init__(self, path):
        self.path = Path(path)
        self.pool = None
        self.marker = None

    @contextmanager
    def connect(self):
        stat = self.path.stat()
        marker = (stat.st_dev, stat.st_ino)
        if self.pool is not None and marker != self.marker:
            self.close()
        if self.pool is None:
            self.pool = GameReadPool(self.path)
            self.marker = marker
        with api.connect(self.pool) as db:
            yield db

    def close(self):
        if self.pool is not None:
            self.pool.close()
        self.pool = self.marker = None


def launch(path, name, job, initial_delay, action, frozen, disabled=False, error_delay=None):
    stopped = threading.Event()

    def run():
        reader = ReadLease(path)
        delay = initial_delay
        try:
            if disabled:
                return
            while not stopped.wait(delay):
                delay = initial_delay
                if frozen():
                    continue
                try:
                    with scope(NATIVE, 'job.' + job):
                        delay = action(reader)
                except Exception as error:
                    delay = initial_delay if error_delay is None else error_delay
                    # Fixed job and exception class only: no SQL, credentials,
                    # recipient, prompt or request identity enters this log.
                    logging.error('Background %s tick failed (%s); will retry',
                                  job, type(error).__name__)
        finally:
            reader.close()

    worker = threading.Thread(target=run, name=name, daemon=True)
    worker.start()
    return worker, stopped


def boss_hint(db, now):
    from .boss_events import legacy_clause
    plain=legacy_clause(db,'boss_events');joined=legacy_clause(db,'e')
    return bool(db.execute("""SELECT 1 WHERE
        EXISTS(SELECT 1 FROM boss_events WHERE settled=0
               AND(status='defeated' OR closes_at<=?)"""+plain+""" LIMIT 1)
        OR EXISTS(SELECT 1 FROM boss_members m
                  JOIN boss_events e ON e.id=m.event_id
                  JOIN game_claims g ON g.student_id=m.student_id
                    AND g.game='boss' AND g.room_id=e.id
                  WHERE e.status='open' AND m.current_id IS NOT NULL
                    AND m.current_issued+60<=?"""+joined+""" LIMIT 1)""", (now, now)).fetchone())


def start_boss(path, frozen, interval_seconds):
    from . import boss_events as boss

    def action(reader):
        now = int(time.time())
        with reader.connect() as db:
            pending = boss_hint(db, now)
        if pending and not frozen():
            with api.connect(path, True) as db:
                if not frozen():
                    boss._advance_due(db, now)
                    boss._settle_due(db, now)
        return interval_seconds

    return launch(path, 'boss-settlement', 'boss', interval_seconds, action, frozen)


def ai_hint(db, now=None):
    from . import practice_ai as ai
    if not ai.available(db):
        return False
    now = now or datetime.now(timezone.utc)
    stale = (now - timedelta(minutes=3)).isoformat(timespec='seconds').replace('+00:00', 'Z')
    return bool(db.execute("""SELECT 1 WHERE
        EXISTS(SELECT 1 FROM practice_ai_jobs j WHERE j.state='queued'
          AND j.generation=(SELECT max(x.generation)FROM practice_ai_jobs x
            WHERE x.provider=j.provider AND x.attempt_id=j.attempt_id
              AND x.position=j.position) LIMIT 1)
        OR EXISTS(SELECT 1 FROM practice_ai_jobs
                  WHERE state='running' AND updated_at<? LIMIT 1)""", (stale,)).fetchone())


def start_ai(path, frozen):
    from . import practice_ai as ai

    def action(reader):
        with reader.connect() as db:
            pending = ai_hint(db)
        if pending and not frozen():
            # Eligibility/latest-generation/reservation/recovery are still
            # owned by the existing write and provider phases in step().
            ai.step(path, frozen=frozen)
        return .75

    return launch(path, 'practice-ai-feedback', 'ai', .75, action, frozen,
                  disabled=os.environ.get('MAM_TOAN_PRACTICE_AI_WORKER') == '0')


def mail_hint(db, at=None):
    from . import mail_delivery as mail
    at = mail.instant(at)
    row = db.execute("""SELECT s.sender_until,
        EXISTS(SELECT 1 FROM mail_outbox WHERE state='sending' LIMIT 1) interrupted,
        EXISTS(SELECT 1 FROM mail_outbox WHERE state='queued' AND next_at<=?
          AND(kind='reset' OR(?=1 AND s.reports_enabled=1)) LIMIT 1) due
        FROM mail_settings s WHERE s.id=1""", (mail.stamp(at), int(mail.report_window(at)))).fetchone()
    if row is None:
        raise sqlite3.OperationalError('Mail scheduler metadata is unavailable')
    return bool((not row['sender_until'] or row['sender_until'] <= mail.stamp(at))
                and (row['interrupted'] or row['due']))


def start_mail(path, frozen, runtime):
    from . import mail_delivery as mail, mail_reports

    def action(reader):
        if not mail.configuration()['available']:
            return 1
        # Draft preparation must run during its existing preparation window,
        # including when the outbox was empty before preparation.
        mail_reports.prepare_due(path, runtime=runtime)
        if frozen():
            return 15
        with reader.connect() as db:
            pending = mail_hint(db)
        if pending and not frozen() and mail.run_once(path, frozen=frozen):
            return 1
        return 15

    return launch(path, 'family-mail-outbox', 'mail', 1, action, frozen, error_delay=15)


def history_hint(db, now_ms=None):
    from . import history_index as history
    if not history.available(db):
        return False
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    return bool(db.execute('SELECT 1 FROM practice_history_work_v2 '
                           'WHERE id=1 AND next_due_ms<=?', (now_ms,)).fetchone())


def start_history(path, frozen):
    from . import history_index as history

    def action(reader):
        with reader.connect() as db:
            pending = history_hint(db)
        if pending and not frozen():
            with api.connect(path, True) as db:
                if not frozen() and history_hint(db):
                    history.tick(db)
        return 5

    return launch(path, 'history-projection', 'history', 5, action, frozen)


def journey_hint(db):
    from . import journey_source_work as source, student_skill_summary as summary
    control = source.control(db)
    if not control or not control['enabled']:
        return bool(summary.available(db) and db.execute(
            'SELECT 1 FROM student_journey_dirty LIMIT 1').fetchone())
    if not control['capture_enabled'] or not control['processing_enabled']:
        return False
    if control['academic_year'] != api.academic()[0]:
        return True
    return bool(db.execute("""SELECT 1 FROM journey_build_v3 b
        WHERE next_due_ms<=? AND(b.phase<>'idle'
          OR b.metadata_done<>b.metadata_revision OR b.policy_done<>?
          OR b.due_at<=? OR EXISTS(SELECT 1 FROM journey_work_v3 w
             WHERE w.student_id=b.student_id AND w.revision>w.done_revision))
        LIMIT 1""", (int(time.time() * 1000), control['policy_revision'], api.stamp())).fetchone())


def start_journey(path, frozen):
    from . import student_skill_summary as summary

    def action(reader):
        with reader.connect() as db:
            pending = journey_hint(db)
        if pending and not frozen():
            with api.connect(path, True) as db:
                if not frozen():
                    db.defer_learning_flush = True
                    result = summary.flush(db, limit=1)
                    if isinstance(result, dict) and not result.get('idle') and not result.get('failed'):
                        return .1
        return 5

    return launch(path, 'journey-projection', 'journey', 5, action, frozen)


def start_metadata(path, frozen):
    from . import public_metadata as metadata
    prepared = None

    def token(reader):
        with reader.connect() as db:
            row = db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
            return (*row, api.academic()[1]) if row else None

    def action(reader):
        nonlocal prepared
        current = token(reader)
        if current is not None and current == prepared:
            return 5
        if not frozen():
            from .export_selection_index import warm as selection_warm
            selection_warm(path,frozen=frozen)
            metadata.warm(path, frozen=frozen)
            from .school_paper_pool import warm as pool_warm
            if pool_warm(path,limit=1,frozen=frozen):return 5
            if frozen():
                prepared = None
            else:
                after = token(reader)
                prepared = current if after == current else None
        return 5

    return launch(path, 'public-metadata', 'metadata', 5, action, frozen)
