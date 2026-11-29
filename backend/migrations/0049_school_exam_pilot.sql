CREATE TABLE school_exam_attempts (
 id TEXT PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id),
 request_key TEXT NOT NULL, paper_id TEXT NOT NULL, snapshot TEXT NOT NULL CHECK(json_valid(snapshot)),
 answers TEXT NOT NULL CHECK(json_valid(answers)), revision INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, due_at TEXT NOT NULL, submitted_at TEXT,
 UNIQUE(student_id,request_key)
);
CREATE INDEX school_exam_owner ON school_exam_attempts(student_id,created_at DESC);
CREATE TRIGGER school_exam_snapshot_fixed BEFORE UPDATE OF student_id,request_key,paper_id,snapshot,created_at,due_at ON school_exam_attempts
 BEGIN SELECT RAISE(ABORT,'School exam snapshot is immutable'); END;
CREATE TRIGGER school_exam_submission_fixed BEFORE UPDATE ON school_exam_attempts WHEN OLD.submitted_at IS NOT NULL
 BEGIN SELECT RAISE(ABORT,'School exam submission is immutable'); END;
