CREATE TABLE school_exam_requests (
 student_id INTEGER NOT NULL REFERENCES students(id),
 request_key TEXT NOT NULL,
 attempt_id TEXT NOT NULL REFERENCES school_exam_attempts(id),
 PRIMARY KEY(student_id,request_key)
);
