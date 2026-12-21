-- F12: bound idle stale-job preflight; no business row rewrite.
CREATE INDEX practice_ai_running_updated_v1 ON practice_ai_jobs(state,updated_at)WHERE state='running';
