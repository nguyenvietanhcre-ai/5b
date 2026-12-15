CREATE TABLE school_retake_requests_v1 (
 student_id INTEGER NOT NULL REFERENCES students(id),
 request_key TEXT NOT NULL,
 from_id TEXT NOT NULL REFERENCES school_exam_attempts(id),
 attempt_id TEXT NOT NULL REFERENCES school_exam_attempts(id),
 PRIMARY KEY(student_id,request_key)
);
