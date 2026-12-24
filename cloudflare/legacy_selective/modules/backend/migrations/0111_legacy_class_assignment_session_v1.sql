-- Legacy F14: restrict metadata joins to already authorized sessions.
-- Additive index only; keep every assignment, score and submission unchanged.
CREATE INDEX legacy_class_assignments_session_v1 ON class_assignments(session_id,id);
