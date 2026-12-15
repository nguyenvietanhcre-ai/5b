CREATE TABLE practice_ai_jobs (
 id TEXT PRIMARY KEY, provider TEXT NOT NULL CHECK(provider IN ('main','school')),
 attempt_id TEXT NOT NULL, student_id INTEGER NOT NULL REFERENCES students(id),
 position INTEGER NOT NULL, question_id TEXT NOT NULL, snapshot_json TEXT NOT NULL,
 submission_text TEXT NOT NULL, state TEXT NOT NULL, result_json TEXT,
 error_json TEXT, transcript_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 generation INTEGER NOT NULL DEFAULT 1, UNIQUE(provider,attempt_id,position,generation)
);
CREATE INDEX practice_ai_due ON practice_ai_jobs(state,created_at);
CREATE INDEX practice_ai_owner ON practice_ai_jobs(student_id,provider,attempt_id,position);
CREATE TABLE practice_ai_uploads (
 id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES practice_ai_jobs(id),
 mime TEXT NOT NULL, payload BLOB NOT NULL, size INTEGER NOT NULL,
 sha256 TEXT NOT NULL, created_at TEXT NOT NULL
);
