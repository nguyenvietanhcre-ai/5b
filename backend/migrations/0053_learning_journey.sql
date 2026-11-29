-- Additive, private learning records. No sample questions, accounts or events.
CREATE TABLE learning_skills (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5),
 prerequisites_json TEXT NOT NULL DEFAULT '[]', lesson_href TEXT NOT NULL DEFAULT '',
 min_evidence INTEGER NOT NULL DEFAULT 3 CHECK(min_evidence BETWEEN 2 AND 30),
 threshold INTEGER NOT NULL DEFAULT 80 CHECK(threshold BETWEEN 1 AND 100),
 revision INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL
);
CREATE TABLE learning_question_tags (
 source_key TEXT PRIMARY KEY, canonical_key TEXT NOT NULL, skills_json TEXT NOT NULL DEFAULT '[]',
 equivalence_key TEXT NOT NULL DEFAULT '', difficulty TEXT NOT NULL DEFAULT '',
 visual_json TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX learning_canonical ON learning_question_tags(canonical_key);
CREATE TABLE learning_evidence (
 student_id INTEGER NOT NULL REFERENCES students(id), source_key TEXT NOT NULL,
 attempt_key TEXT NOT NULL, skill_id TEXT NOT NULL REFERENCES learning_skills(id),
 earned REAL NOT NULL CHECK(earned>=0), maximum REAL NOT NULL CHECK(maximum>0 AND earned<=maximum),
 first_attempt INTEGER NOT NULL CHECK(first_attempt IN(0,1)), assistance TEXT NOT NULL,
 equivalence_key TEXT NOT NULL, finished_at TEXT NOT NULL, href TEXT NOT NULL,
 PRIMARY KEY(student_id,attempt_key,source_key,skill_id)
);
CREATE INDEX learning_evidence_child ON learning_evidence(student_id,finished_at DESC);
CREATE TABLE learning_task_states (
 student_id INTEGER NOT NULL REFERENCES students(id), task_key TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN('todo','done')), updated_at TEXT NOT NULL,
 PRIMARY KEY(student_id,task_key)
);
CREATE TABLE learning_assistance (
 student_id INTEGER NOT NULL REFERENCES students(id), attempt_key TEXT NOT NULL,
 source_key TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN('hint','visual')),
 created_at TEXT NOT NULL, PRIMARY KEY(student_id,attempt_key,source_key,kind)
);
CREATE TABLE learning_events (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN('curriculum','clc','graded')),
 grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5), month TEXT NOT NULL,
 opens_at TEXT NOT NULL, closes_at TEXT NOT NULL, results_at TEXT NOT NULL,
 duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 1 AND 240),
 snapshot_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN('draft','published','closed')),
 assessor_id INTEGER REFERENCES staff_users(id), review_json TEXT NOT NULL DEFAULT '{}',
 revision INTEGER NOT NULL DEFAULT 1, created_by INTEGER NOT NULL REFERENCES staff_users(id), created_at TEXT NOT NULL
);
CREATE INDEX learning_events_grade ON learning_events(grade,month,status);
CREATE TRIGGER learning_event_snapshot_fixed BEFORE UPDATE OF title,kind,grade,month,opens_at,closes_at,results_at,duration_minutes,snapshot_json,assessor_id,review_json ON learning_events WHEN OLD.status!='draft'
BEGIN SELECT RAISE(ABORT,'Published assessment is immutable'); END;
CREATE TABLE learning_event_roster (
 event_id TEXT NOT NULL REFERENCES learning_events(id), student_id INTEGER NOT NULL REFERENCES students(id),
 PRIMARY KEY(event_id,student_id)
);
CREATE TABLE learning_event_attempts (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES learning_events(id),
 student_id INTEGER NOT NULL REFERENCES students(id), started_at TEXT NOT NULL, due_at TEXT NOT NULL,
 submitted_at TEXT, answers_json TEXT NOT NULL DEFAULT '{}', revision INTEGER NOT NULL DEFAULT 0,
 first_attempt INTEGER NOT NULL CHECK(first_attempt IN(0,1)), retry_of TEXT REFERENCES learning_event_attempts(id),
 assistance INTEGER NOT NULL DEFAULT 0 CHECK(assistance IN(0,1)), earned REAL, maximum REAL NOT NULL CHECK(maximum>0),
 grading_json TEXT, graded_at TEXT, published_at TEXT,
 CHECK(earned IS NULL OR earned BETWEEN 0 AND maximum)
);
CREATE UNIQUE INDEX learning_first_attempt ON learning_event_attempts(event_id,student_id) WHERE first_attempt=1;
CREATE INDEX learning_event_owner ON learning_event_attempts(student_id,event_id,started_at);
CREATE TRIGGER learning_attempt_identity_fixed BEFORE UPDATE OF event_id,student_id,started_at,due_at,first_attempt,retry_of,maximum ON learning_event_attempts
BEGIN SELECT RAISE(ABORT,'Attempt identity is immutable'); END;
CREATE TRIGGER learning_attempt_answers_fixed BEFORE UPDATE OF answers_json,submitted_at,assistance ON learning_event_attempts WHEN OLD.submitted_at IS NOT NULL
BEGIN SELECT RAISE(ABORT,'Submitted answers are immutable'); END;
CREATE TABLE learning_event_requests (
 student_id INTEGER NOT NULL REFERENCES students(id), request_key TEXT NOT NULL,
 payload_hash TEXT NOT NULL, attempt_id TEXT NOT NULL REFERENCES learning_event_attempts(id),
 PRIMARY KEY(student_id,request_key)
);
CREATE TABLE learning_event_files (
 id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES learning_event_attempts(id), position INTEGER NOT NULL,
 filename TEXT NOT NULL, mime TEXT NOT NULL, sha256 TEXT NOT NULL, payload BLOB NOT NULL,
 created_at TEXT NOT NULL, UNIQUE(attempt_id,position,sha256)
);
CREATE TABLE learning_grade_audit (
 id INTEGER PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES learning_event_attempts(id),
 staff_id INTEGER NOT NULL REFERENCES staff_users(id), before_json TEXT, after_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE learning_correction_sessions (
 event_id TEXT PRIMARY KEY REFERENCES learning_events(id), starts_at TEXT NOT NULL,
 ends_at TEXT NOT NULL, location TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
 CHECK(ends_at>starts_at)
);
