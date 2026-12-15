-- Read indexes only. No learner row, entitlement, balance or issued paper changes.
CREATE INDEX context_submitted_history_v1 ON context_questions(student_id,submitted_at DESC) WHERE submitted_at IS NOT NULL;
CREATE INDEX learning_pending_due_v1 ON learning_event_attempts(student_id,due_at) WHERE submitted_at IS NULL;
CREATE INDEX learning_open_events_v1 ON learning_events(grade,closes_at) WHERE status='published';
CREATE INDEX boss_unsettled_due_v1 ON boss_events(settled,closes_at) WHERE settled=0;
CREATE INDEX trial_absolute_expiry_v1 ON trial_sessions(absolute_expires_at);
CREATE INDEX trial_idle_expiry_v1 ON trial_sessions(last_activity_at);
CREATE INDEX trial_revoked_expiry_v1 ON trial_sessions(revoked_at) WHERE revoked_at IS NOT NULL;
CREATE INDEX trial_counter_expiry_v1 ON trial_counters(expires_at);
CREATE INDEX trial_package_expiry_v1 ON trial_keep_packages(expires_at);
CREATE INDEX trial_browser_expiry_v1 ON trial_browsers(expires_at);
