-- Refresh disposable school-history scores under the source-first matrix policy.
-- No attempt, answer, attachment, AI snapshot/result or ledger is changed.
UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1;
INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket)
SELECT DISTINCT s.student_id,s.provider,s.root_key,
 (SELECT capture_revision FROM practice_history_work_v2 WHERE id=1)
FROM practice_history_sources_v2 s JOIN school_exam_attempts a
 ON s.provider='school' AND s.attempt_key=a.id AND s.student_id=a.student_id
WHERE a.submitted_at IS NOT NULL
ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
