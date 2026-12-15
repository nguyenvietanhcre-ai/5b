CREATE TABLE question_reports_v1 (
 id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id),
 provider TEXT NOT NULL, attempt_key TEXT NOT NULL, position INTEGER NOT NULL,
 source_kind TEXT NOT NULL, source_key TEXT NOT NULL, version_id INTEGER,
 core_id INTEGER, core_version_id INTEGER, topic_key TEXT NOT NULL DEFAULT '',
 wallet_kind TEXT, charge_key TEXT, refund_source TEXT,
 question_json TEXT NOT NULL, reason TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN('pending','accepted','rejected')),
 decision_message TEXT NOT NULL DEFAULT '', decision_scope TEXT,
 staff_id INTEGER REFERENCES staff_users(id),created_at TEXT NOT NULL,decided_at TEXT,
 UNIQUE(student_id,source_kind,source_key)
);
CREATE INDEX question_reports_status_v1 ON question_reports_v1(status,created_at DESC,id DESC);
CREATE TABLE question_withdrawals_v1 (
 source_kind TEXT NOT NULL,source_key TEXT NOT NULL,report_id INTEGER NOT NULL REFERENCES question_reports_v1(id),
 created_at TEXT NOT NULL,PRIMARY KEY(source_kind,source_key)
);
CREATE TABLE question_feedback_notices_v1 (
 id INTEGER PRIMARY KEY,student_id INTEGER NOT NULL REFERENCES students(id),report_id INTEGER NOT NULL REFERENCES question_reports_v1(id),
 message TEXT NOT NULL,wallet_kind TEXT,claim_key TEXT,refund_source TEXT,
 created_at TEXT NOT NULL,read_at TEXT,claimed_at TEXT,
 UNIQUE(student_id,report_id),UNIQUE(student_id,claim_key)
);
CREATE INDEX question_feedback_notice_owner_v1 ON question_feedback_notices_v1(student_id,id DESC);
CREATE INDEX practice_history_main_v1 ON exam_attempts(student_id,status,submitted_at DESC,id DESC);
CREATE INDEX practice_history_pending_v1 ON exam_attempts(student_id,status,started_at DESC,id DESC);
CREATE INDEX practice_history_school_v1 ON school_exam_attempts(student_id,submitted_at DESC,created_at DESC,id DESC);
