CREATE TABLE practice_sessions_v3 (
 provider TEXT NOT NULL CHECK(provider IN ('main','school')),
 attempt_key TEXT NOT NULL,
 student_id INTEGER NOT NULL REFERENCES students(id),
 state TEXT NOT NULL CHECK(state IN ('running','paused','submitted')),
 remaining_ms INTEGER NOT NULL CHECK(remaining_ms>=0),
 total_ms INTEGER NOT NULL CHECK(total_ms>=0),
 checkpoint_at REAL NOT NULL,
 lease_until REAL NOT NULL,
 PRIMARY KEY(provider,attempt_key)
);
CREATE INDEX practice_sessions_student ON practice_sessions_v3(student_id,state);
