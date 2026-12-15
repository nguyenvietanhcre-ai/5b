-- Additive outbox; no registration email and no rewrite of historical accounts.
CREATE TABLE mail_settings (
 id INTEGER PRIMARY KEY CHECK(id=1), reports_enabled INTEGER NOT NULL DEFAULT 0 CHECK(reports_enabled IN(0,1)),
 sender_claim TEXT, sender_until TEXT, last_error TEXT, last_tick TEXT, quota_json TEXT, quota_at TEXT
);
INSERT INTO mail_settings(id) VALUES(1);
CREATE TABLE mail_recipients (
 family_id INTEGER PRIMARY KEY REFERENCES family_accounts(id), email TEXT NOT NULL,
 opted_in INTEGER NOT NULL CHECK(opted_in IN(0,1)), confirmed_at TEXT NOT NULL, confirmed_by INTEGER NOT NULL REFERENCES staff_users(id)
);
CREATE TABLE mail_reports (
 id TEXT PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES family_accounts(id), week TEXT NOT NULL,
 snapshot_json TEXT NOT NULL, comment TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'draft' CHECK(state IN('draft','approved','cancelled')),
 approved_by INTEGER REFERENCES staff_users(id), created_at TEXT NOT NULL, UNIQUE(family_id,week)
);
CREATE TABLE mail_outbox (
 id TEXT PRIMARY KEY, event_key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL CHECK(kind IN('reset','report')),
 family_id INTEGER NOT NULL REFERENCES family_accounts(id), recipient TEXT NOT NULL, ref TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN('queued','sending','accepted','delivered','unknown','failed','cancelled','captured','bounced','complained')),
 created_at TEXT NOT NULL, expires_at TEXT NOT NULL, next_at TEXT NOT NULL,
 attempted_at TEXT, provider_id TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, provider TEXT
);
CREATE INDEX mail_pending ON mail_outbox(state,kind,next_at,created_at);
CREATE TABLE mail_attempts (
 id INTEGER PRIMARY KEY, outbox_id TEXT NOT NULL REFERENCES mail_outbox(id), started_at TEXT NOT NULL,
 counted INTEGER NOT NULL DEFAULT 1 CHECK(counted IN(0,1)), outcome TEXT NOT NULL DEFAULT 'unknown'
);
CREATE INDEX mail_attempt_quota ON mail_attempts(started_at,counted);
CREATE TABLE mail_events (id TEXT PRIMARY KEY, received_at TEXT NOT NULL, provider_id TEXT NOT NULL, type TEXT NOT NULL);
CREATE TABLE mail_suppressions (email TEXT PRIMARY KEY COLLATE NOCASE, reason TEXT NOT NULL, created_at TEXT NOT NULL);
