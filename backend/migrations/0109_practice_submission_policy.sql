-- Pin new submission behavior separately from immutable source and answers.
CREATE TABLE school_submission_policy_v1 (
 attempt_id TEXT PRIMARY KEY REFERENCES school_exam_attempts(id),
 writing_only INTEGER NOT NULL CHECK(writing_only IN (0,1)),
 source_choices INTEGER NOT NULL CHECK(source_choices IN (0,1)),
 created_at TEXT NOT NULL
);
CREATE TABLE main_submission_policy_v1 (
 attempt_id INTEGER PRIMARY KEY REFERENCES exam_attempts(id),
 created_at TEXT NOT NULL
);
