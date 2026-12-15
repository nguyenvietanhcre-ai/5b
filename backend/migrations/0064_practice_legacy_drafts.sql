-- Keep prior attempts and answers intact; only add paused clock sidecars.
INSERT OR IGNORE INTO practice_sessions_v3
 SELECT 'main',CAST(a.exam_id AS TEXT),a.student_id,'paused',
 max(0,CAST((julianday(a.due_at)-julianday('now'))*86400000 AS INTEGER)),
 e.duration_minutes*60000,CAST(strftime('%s','now') AS REAL),0
 FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.status='in_progress';
INSERT OR IGNORE INTO practice_sessions_v3
 SELECT 'school',a.id,a.student_id,'paused',
 max(0,CAST((julianday(a.due_at)-julianday('now'))*86400000 AS INTEGER)),
 CAST(json_extract(a.snapshot,'$.duration') AS INTEGER)*60000,CAST(strftime('%s','now') AS REAL),0
 FROM school_exam_attempts a WHERE a.submitted_at IS NULL;
