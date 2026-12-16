-- Derived data only. Existing attempts, balances and immutable pins stay intact.
CREATE TABLE student_skill_summary (
 student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
 skill_id TEXT NOT NULL REFERENCES learning_skills(id) ON DELETE CASCADE,
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
 tasks_json TEXT NOT NULL CHECK(json_valid(tasks_json)),
 PRIMARY KEY(student_id,skill_id)
);
CREATE TABLE student_journey_state (
 student_id INTEGER PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
 revision INTEGER NOT NULL CHECK(revision>0),
 next_due_at TEXT,
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
);
CREATE TABLE student_journey_attempts (
 student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
 provider TEXT NOT NULL CHECK(provider IN ('main','school','event','context')),
 attempt_id TEXT NOT NULL,
 sequence INTEGER NOT NULL,
 created_at TEXT NOT NULL,
 history_json TEXT NOT NULL CHECK(json_valid(history_json)),
 progress_json TEXT CHECK(progress_json IS NULL OR json_valid(progress_json)),
 PRIMARY KEY(student_id,provider,attempt_id)
);
CREATE INDEX student_journey_recent ON student_journey_attempts(student_id,provider,sequence DESC);
CREATE INDEX student_journey_created ON student_journey_attempts(student_id,provider,created_at DESC);
CREATE INDEX journey_publication_due ON learning_event_attempts(student_id,published_at) WHERE earned IS NOT NULL;
CREATE TABLE student_journey_dirty (
 student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
 provider TEXT NOT NULL CHECK(provider IN ('main','school','event','context','skill','rebuild')),
 attempt_id TEXT NOT NULL,
 PRIMARY KEY(student_id,provider,attempt_id)
);

CREATE TRIGGER journey_exam_attempts_insert AFTER INSERT ON exam_attempts WHEN NEW.status='submitted' BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'main',CAST(NEW.exam_id AS TEXT)); END;

CREATE TRIGGER journey_exam_attempts_update AFTER UPDATE ON exam_attempts WHEN (NEW.status='submitted') OR (OLD.status='submitted') BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'main',CAST(NEW.exam_id AS TEXT));INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'main',CAST(OLD.exam_id AS TEXT)); END;

CREATE TRIGGER journey_exam_attempts_delete AFTER DELETE ON exam_attempts WHEN OLD.status='submitted' BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'main',CAST(OLD.exam_id AS TEXT)); END;

CREATE TRIGGER journey_school_exam_attempts_insert AFTER INSERT ON school_exam_attempts WHEN NEW.submitted_at IS NOT NULL BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'school',CAST(NEW.id AS TEXT)); END;

CREATE TRIGGER journey_school_exam_attempts_update AFTER UPDATE ON school_exam_attempts WHEN (NEW.submitted_at IS NOT NULL) OR (OLD.submitted_at IS NOT NULL) BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'school',CAST(NEW.id AS TEXT));INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'school',CAST(OLD.id AS TEXT)); END;

CREATE TRIGGER journey_school_exam_attempts_delete AFTER DELETE ON school_exam_attempts WHEN OLD.submitted_at IS NOT NULL BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'school',CAST(OLD.id AS TEXT)); END;

CREATE TRIGGER journey_context_questions_insert AFTER INSERT ON context_questions WHEN NEW.submitted_at IS NOT NULL BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'context',CAST(NEW.id AS TEXT)); END;

CREATE TRIGGER journey_context_questions_update AFTER UPDATE ON context_questions WHEN (NEW.submitted_at IS NOT NULL) OR (OLD.submitted_at IS NOT NULL) BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'context',CAST(NEW.id AS TEXT));INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'context',CAST(OLD.id AS TEXT)); END;

CREATE TRIGGER journey_context_questions_delete AFTER DELETE ON context_questions WHEN OLD.submitted_at IS NOT NULL BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'context',CAST(OLD.id AS TEXT)); END;

CREATE TRIGGER journey_learning_event_attempts_insert AFTER INSERT ON learning_event_attempts WHEN 1 BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'event',CAST(NEW.id AS TEXT)); END;

CREATE TRIGGER journey_learning_event_attempts_update AFTER UPDATE ON learning_event_attempts WHEN OLD.submitted_at IS NOT NEW.submitted_at OR OLD.earned IS NOT NEW.earned OR OLD.grading_json IS NOT NEW.grading_json OR OLD.published_at IS NOT NEW.published_at OR OLD.due_at IS NOT NEW.due_at OR OLD.event_id IS NOT NEW.event_id OR OLD.first_attempt IS NOT NEW.first_attempt OR OLD.assistance IS NOT NEW.assistance OR OLD.started_at IS NOT NEW.started_at BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'event',CAST(NEW.id AS TEXT));INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'event',CAST(OLD.id AS TEXT)); END;

CREATE TRIGGER journey_learning_event_attempts_delete AFTER DELETE ON learning_event_attempts WHEN 1 BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'event',CAST(OLD.id AS TEXT)); END;

CREATE TRIGGER journey_answers_insert AFTER INSERT ON exam_answers BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE id=NEW.attempt_id AND status='submitted'; END;

CREATE TRIGGER journey_assistance_insert AFTER INSERT ON learning_assistance BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT NEW.student_id,substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1),substr(NEW.attempt_key,instr(NEW.attempt_key,':')+1) WHERE substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1) IN ('main','school','event','context'); END;

CREATE TRIGGER journey_evidence_insert AFTER INSERT ON learning_evidence BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'skill',CAST(NEW.skill_id AS TEXT)); END;

CREATE TRIGGER journey_answers_update AFTER UPDATE ON exam_answers BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE id=NEW.attempt_id AND status='submitted'; END;

CREATE TRIGGER journey_assistance_update AFTER UPDATE ON learning_assistance BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT NEW.student_id,substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1),substr(NEW.attempt_key,instr(NEW.attempt_key,':')+1) WHERE substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1) IN ('main','school','event','context'); END;

CREATE TRIGGER journey_evidence_update AFTER UPDATE ON learning_evidence BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'skill',CAST(NEW.skill_id AS TEXT)); END;

CREATE TRIGGER journey_answers_delete AFTER DELETE ON exam_answers BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE id=OLD.attempt_id AND status='submitted'; END;

CREATE TRIGGER journey_assistance_delete AFTER DELETE ON learning_assistance BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT OLD.student_id,substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1),substr(OLD.attempt_key,instr(OLD.attempt_key,':')+1) WHERE substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1) IN ('main','school','event','context'); END;

CREATE TRIGGER journey_evidence_delete AFTER DELETE ON learning_evidence BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'skill',CAST(OLD.skill_id AS TEXT)); END;

CREATE TRIGGER journey_learning_skills_insert AFTER INSERT ON learning_skills BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT id,'rebuild','policy' FROM students; END;

CREATE TRIGGER journey_learning_skills_update AFTER UPDATE ON learning_skills BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT id,'rebuild','policy' FROM students; END;

CREATE TRIGGER journey_learning_skills_delete AFTER DELETE ON learning_skills BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT id,'rebuild','policy' FROM students; END;

CREATE TRIGGER journey_learning_question_tags_insert AFTER INSERT ON learning_question_tags BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT id,'rebuild','policy' FROM students; END;

CREATE TRIGGER journey_learning_question_tags_update AFTER UPDATE ON learning_question_tags BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT id,'rebuild','policy' FROM students; END;

CREATE TRIGGER journey_learning_question_tags_delete AFTER DELETE ON learning_question_tags BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT id,'rebuild','policy' FROM students; END;

CREATE TRIGGER journey_learning_events_insert AFTER INSERT ON learning_events BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'event',id FROM learning_event_attempts WHERE event_id=NEW.id; END;

CREATE TRIGGER journey_study_retakes_insert AFTER INSERT ON study_retakes BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'main',CAST(NEW.exam_id AS TEXT)); END;

CREATE TRIGGER journey_school_exam_retakes_v1_insert AFTER INSERT ON school_exam_retakes_v1 BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'school',CAST(NEW.attempt_id AS TEXT)); END;

CREATE TRIGGER journey_learning_events_update AFTER UPDATE ON learning_events BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'event',id FROM learning_event_attempts WHERE event_id=NEW.id; END;

CREATE TRIGGER journey_study_retakes_update AFTER UPDATE ON study_retakes BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'main',CAST(NEW.exam_id AS TEXT)); END;

CREATE TRIGGER journey_school_exam_retakes_v1_update AFTER UPDATE ON school_exam_retakes_v1 BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.student_id,'school',CAST(NEW.attempt_id AS TEXT)); END;

CREATE TRIGGER journey_learning_events_delete AFTER DELETE ON learning_events BEGIN INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'event',id FROM learning_event_attempts WHERE event_id=OLD.id; END;

CREATE TRIGGER journey_study_retakes_delete AFTER DELETE ON study_retakes BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'main',CAST(OLD.exam_id AS TEXT)); END;

CREATE TRIGGER journey_school_exam_retakes_v1_delete AFTER DELETE ON school_exam_retakes_v1 BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'school',CAST(OLD.attempt_id AS TEXT)); END;

CREATE TRIGGER journey_task_revision_insert AFTER INSERT ON learning_task_states BEGIN UPDATE student_journey_state SET revision=revision+1 WHERE student_id=NEW.student_id; END;

CREATE TRIGGER journey_task_revision_update AFTER UPDATE ON learning_task_states WHEN OLD.state IS NOT NEW.state BEGIN UPDATE student_journey_state SET revision=revision+1 WHERE student_id=NEW.student_id; END;

CREATE TRIGGER journey_task_revision_delete AFTER DELETE ON learning_task_states BEGIN UPDATE student_journey_state SET revision=revision+1 WHERE student_id=OLD.student_id; END;

CREATE TRIGGER journey_student_insert AFTER INSERT ON students BEGIN INSERT OR IGNORE INTO student_journey_dirty VALUES(NEW.id,'rebuild',CAST('new' AS TEXT)); END;

INSERT OR IGNORE INTO student_journey_dirty SELECT id,'rebuild','backfill' FROM students;
