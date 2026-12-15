CREATE TABLE video_exercise_sources_v1 (
 video_id TEXT NOT NULL,
 version_id INTEGER NOT NULL REFERENCES question_versions(id),
 dictionary_type_code TEXT NOT NULL,
 approved INTEGER NOT NULL DEFAULT 0 CHECK(approved IN(0,1)),
 PRIMARY KEY(video_id,version_id)
);
CREATE TABLE school_exam_retakes_v1 (
 attempt_id TEXT PRIMARY KEY REFERENCES school_exam_attempts(id),
 root_id TEXT NOT NULL REFERENCES school_exam_attempts(id),
 from_id TEXT NOT NULL REFERENCES school_exam_attempts(id),
 student_id INTEGER NOT NULL REFERENCES students(id),
 request_key TEXT NOT NULL,
 UNIQUE(student_id,request_key)
);
CREATE INDEX school_retakes_root_v1 ON school_exam_retakes_v1(student_id,root_id);
CREATE TABLE practice_history_scores_v1 (
 provider TEXT NOT NULL,
 attempt_key TEXT NOT NULL,
 student_id INTEGER NOT NULL REFERENCES students(id),
 source_revision TEXT NOT NULL,
 score REAL,
 perfect INTEGER NOT NULL,
 PRIMARY KEY(provider,attempt_key)
);
