-- The submitted-history subquery filters by student and status, then ID.
-- Keep all attempts untouched and avoid scanning other students' history.
CREATE INDEX exam_attempts_student_status_v4 ON exam_attempts(student_id,status,id DESC);
