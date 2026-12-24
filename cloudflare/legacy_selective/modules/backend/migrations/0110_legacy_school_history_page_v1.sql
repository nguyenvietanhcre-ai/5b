-- Legacy F02: cover the existing stable owned history order, including ties.
-- Additive index only; keep the previous index and every business row.
CREATE INDEX legacy_school_history_owner_page_v1
 ON school_exam_attempts(student_id,created_at DESC,id DESC);
