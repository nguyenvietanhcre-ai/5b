CREATE TABLE signup_trial_pool_state_v2(id INTEGER PRIMARY KEY CHECK(id=1),revision TEXT NOT NULL);
CREATE TABLE signup_trial_school_issues_v2 (
 id INTEGER PRIMARY KEY,
 family_id INTEGER NOT NULL REFERENCES family_signup_trials_v1(family_id),
 student_id INTEGER NOT NULL REFERENCES students(id),
 request_key TEXT NOT NULL,
 attempt_id TEXT NOT NULL UNIQUE REFERENCES school_exam_attempts(id),
 created_at TEXT NOT NULL,
 UNIQUE(student_id,request_key)
);
CREATE INDEX signup_trial_school_family ON signup_trial_school_issues_v2(family_id);
CREATE TRIGGER signup_trial_school_no_update BEFORE UPDATE ON signup_trial_school_issues_v2 BEGIN SELECT RAISE(ABORT,'Trial school issues are immutable'); END;
CREATE TRIGGER signup_trial_school_no_delete BEFORE DELETE ON signup_trial_school_issues_v2 BEGIN SELECT RAISE(ABORT,'Trial school issues are immutable'); END;
CREATE TRIGGER signup_trial_bank_revision_insert AFTER INSERT ON signup_trial_bank_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER signup_trial_bank_revision_update AFTER UPDATE ON signup_trial_bank_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER signup_trial_bank_revision_delete AFTER DELETE ON signup_trial_bank_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER signup_trial_identity_insert AFTER INSERT ON learning_question_tags BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER signup_trial_identity_update AFTER UPDATE OF source_key,canonical_key ON learning_question_tags BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER signup_trial_identity_delete AFTER DELETE ON learning_question_tags BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
