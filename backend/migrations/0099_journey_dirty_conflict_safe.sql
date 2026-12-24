-- F01: guard derived queue inserts explicitly; outer UPSERT overrides OR IGNORE.
-- Preserve table shape, source rows, trigger events/WHEN and old/new invalidation.
-- DISTINCT also coalesces fanout within one source statement.

DROP TRIGGER journey_answer_old_owner;
CREATE TRIGGER journey_answer_old_owner AFTER UPDATE ON exam_answers WHEN OLD.attempt_id IS NOT NEW.attempt_id BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE id=OLD.attempt_id AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_answers_delete;
CREATE TRIGGER journey_answers_delete AFTER DELETE ON exam_answers BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE id=OLD.attempt_id AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_answers_insert;
CREATE TRIGGER journey_answers_insert AFTER INSERT ON exam_answers BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE id=NEW.attempt_id AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_answers_update;
CREATE TRIGGER journey_answers_update AFTER UPDATE ON exam_answers BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE id=NEW.attempt_id AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_assistance_delete;
CREATE TRIGGER journey_assistance_delete AFTER DELETE ON learning_assistance BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1) AS provider, substr(OLD.attempt_key,instr(OLD.attempt_key,':')+1) AS attempt_id WHERE substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1) IN ('main','school','event','context')) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_assistance_insert;
CREATE TRIGGER journey_assistance_insert AFTER INSERT ON learning_assistance BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1) AS provider, substr(NEW.attempt_key,instr(NEW.attempt_key,':')+1) AS attempt_id WHERE substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1) IN ('main','school','event','context')) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_assistance_old_owner;
CREATE TRIGGER journey_assistance_old_owner AFTER UPDATE ON learning_assistance WHEN OLD.student_id IS NOT NEW.student_id OR OLD.attempt_key IS NOT NEW.attempt_key BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1) AS provider, substr(OLD.attempt_key,instr(OLD.attempt_key,':')+1) AS attempt_id WHERE substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1)IN('main','school','event','context')) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_assistance_update;
CREATE TRIGGER journey_assistance_update AFTER UPDATE ON learning_assistance BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1) AS provider, substr(NEW.attempt_key,instr(NEW.attempt_key,':')+1) AS attempt_id WHERE substr(NEW.attempt_key,1,instr(NEW.attempt_key,':')-1) IN ('main','school','event','context')) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_context_questions_delete;
CREATE TRIGGER journey_context_questions_delete AFTER DELETE ON context_questions WHEN OLD.submitted_at IS NOT NULL BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'context' AS provider, CAST(OLD.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_context_questions_insert;
CREATE TRIGGER journey_context_questions_insert AFTER INSERT ON context_questions WHEN NEW.submitted_at IS NOT NULL BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'context' AS provider, CAST(NEW.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_context_questions_update;
CREATE TRIGGER journey_context_questions_update AFTER UPDATE ON context_questions WHEN (NEW.submitted_at IS NOT NULL) OR (OLD.submitted_at IS NOT NULL) BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'context' AS provider, CAST(NEW.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'context' AS provider, CAST(OLD.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_evidence_delete;
CREATE TRIGGER journey_evidence_delete AFTER DELETE ON learning_evidence BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'skill' AS provider, CAST(OLD.skill_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_evidence_insert;
CREATE TRIGGER journey_evidence_insert AFTER INSERT ON learning_evidence BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'skill' AS provider, CAST(NEW.skill_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_evidence_old_owner;
CREATE TRIGGER journey_evidence_old_owner AFTER UPDATE ON learning_evidence WHEN OLD.student_id IS NOT NEW.student_id OR OLD.skill_id IS NOT NEW.skill_id BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'skill' AS provider, OLD.skill_id AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_evidence_update;
CREATE TRIGGER journey_evidence_update AFTER UPDATE ON learning_evidence BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'skill' AS provider, CAST(NEW.skill_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_exam_attempts_delete;
CREATE TRIGGER journey_exam_attempts_delete AFTER DELETE ON exam_attempts WHEN OLD.status='submitted' BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'main' AS provider, CAST(OLD.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_exam_attempts_insert;
CREATE TRIGGER journey_exam_attempts_insert AFTER INSERT ON exam_attempts WHEN NEW.status='submitted' BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'main' AS provider, CAST(NEW.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_exam_attempts_update;
CREATE TRIGGER journey_exam_attempts_update AFTER UPDATE ON exam_attempts WHEN (NEW.status='submitted') OR (OLD.status='submitted') BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'main' AS provider, CAST(NEW.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'main' AS provider, CAST(OLD.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_exam_metadata;
CREATE TRIGGER journey_exam_metadata AFTER UPDATE OF title,grade_level,mode ON exams BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE exam_id=NEW.id AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_item_delete;
CREATE TRIGGER journey_item_delete AFTER DELETE ON exam_items BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE exam_id=OLD.exam_id AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_item_insert;
CREATE TRIGGER journey_item_insert AFTER INSERT ON exam_items BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE exam_id=NEW.exam_id AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_item_update;
CREATE TRIGGER journey_item_update AFTER UPDATE ON exam_items BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'main' AS provider, CAST(exam_id AS TEXT) AS attempt_id FROM exam_attempts WHERE exam_id IN(OLD.exam_id,NEW.exam_id) AND status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_learning_event_attempts_delete;
CREATE TRIGGER journey_learning_event_attempts_delete AFTER DELETE ON learning_event_attempts WHEN 1 BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'event' AS provider, CAST(OLD.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_learning_event_attempts_insert;
CREATE TRIGGER journey_learning_event_attempts_insert AFTER INSERT ON learning_event_attempts WHEN 1 BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'event' AS provider, CAST(NEW.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_learning_event_attempts_update;
CREATE TRIGGER journey_learning_event_attempts_update AFTER UPDATE ON learning_event_attempts WHEN OLD.submitted_at IS NOT NEW.submitted_at OR OLD.earned IS NOT NEW.earned OR OLD.grading_json IS NOT NEW.grading_json OR OLD.published_at IS NOT NEW.published_at OR OLD.due_at IS NOT NEW.due_at OR OLD.event_id IS NOT NEW.event_id OR OLD.first_attempt IS NOT NEW.first_attempt OR OLD.assistance IS NOT NEW.assistance OR OLD.started_at IS NOT NEW.started_at BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'event' AS provider, CAST(NEW.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'event' AS provider, CAST(OLD.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_learning_events_delete;
CREATE TRIGGER journey_learning_events_delete AFTER DELETE ON learning_events BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'event' AS provider, id AS attempt_id FROM learning_event_attempts WHERE event_id=OLD.id) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_learning_events_insert;
CREATE TRIGGER journey_learning_events_insert AFTER INSERT ON learning_events BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'event' AS provider, id AS attempt_id FROM learning_event_attempts WHERE event_id=NEW.id) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_learning_events_update;
CREATE TRIGGER journey_learning_events_update AFTER UPDATE ON learning_events BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT student_id AS student_id, 'event' AS provider, id AS attempt_id FROM learning_event_attempts WHERE event_id=NEW.id) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_learning_question_tags_delete;
CREATE TRIGGER journey_learning_question_tags_delete AFTER DELETE ON learning_question_tags BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT state.student_id AS student_id, 'rebuild' AS provider, 'policy' AS attempt_id FROM student_journey_state state
 WHERE state.student_id IN(
  SELECT e.student_id FROM learning_evidence e JOIN(SELECT OLD.source_key AS source_key) keys ON e.source_key=keys.source_key
  UNION
  SELECT a.student_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id JOIN(SELECT OLD.source_key AS source_key) keys
   ON substr(keys.source_key,1,8)='version:' AND i.question_version_id=CAST(substr(keys.source_key,9)AS INTEGER)
   WHERE a.status='submitted'
  UNION
  SELECT q.student_id FROM context_questions q JOIN(SELECT OLD.source_key AS source_key) keys
   ON substr(keys.source_key,1,8)='context:' AND q.core_id=substr(keys.source_key,9)
   WHERE q.submitted_at IS NOT NULL
  UNION
  SELECT a.student_id FROM school_exam_attempts a JOIN student_journey_state cached ON cached.student_id=a.student_id
   JOIN(SELECT OLD.source_key AS source_key) keys ON substr(keys.source_key,1,7)='school:'
   WHERE a.submitted_at IS NOT NULL AND EXISTS(
    SELECT 1 FROM json_each(a.snapshot,'$.questions') q WHERE json_extract(q.value,'$.id')=substr(keys.source_key,8))
  UNION
  SELECT a.student_id FROM learning_events e JOIN learning_event_attempts a ON a.event_id=e.id
   JOIN(SELECT OLD.source_key AS source_key) keys ON EXISTS(
    SELECT 1 FROM json_each(e.snapshot_json,'$.questions') q WHERE json_extract(q.value,'$.sourceKey')=keys.source_key)
   WHERE a.submitted_at IS NOT NULL
 )) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_learning_question_tags_insert;
CREATE TRIGGER journey_learning_question_tags_insert AFTER INSERT ON learning_question_tags BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT state.student_id AS student_id, 'rebuild' AS provider, 'policy' AS attempt_id FROM student_journey_state state
 WHERE state.student_id IN(
  SELECT e.student_id FROM learning_evidence e JOIN(SELECT NEW.source_key AS source_key) keys ON e.source_key=keys.source_key
  UNION
  SELECT a.student_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id JOIN(SELECT NEW.source_key AS source_key) keys
   ON substr(keys.source_key,1,8)='version:' AND i.question_version_id=CAST(substr(keys.source_key,9)AS INTEGER)
   WHERE a.status='submitted'
  UNION
  SELECT q.student_id FROM context_questions q JOIN(SELECT NEW.source_key AS source_key) keys
   ON substr(keys.source_key,1,8)='context:' AND q.core_id=substr(keys.source_key,9)
   WHERE q.submitted_at IS NOT NULL
  UNION
  SELECT a.student_id FROM school_exam_attempts a JOIN student_journey_state cached ON cached.student_id=a.student_id
   JOIN(SELECT NEW.source_key AS source_key) keys ON substr(keys.source_key,1,7)='school:'
   WHERE a.submitted_at IS NOT NULL AND EXISTS(
    SELECT 1 FROM json_each(a.snapshot,'$.questions') q WHERE json_extract(q.value,'$.id')=substr(keys.source_key,8))
  UNION
  SELECT a.student_id FROM learning_events e JOIN learning_event_attempts a ON a.event_id=e.id
   JOIN(SELECT NEW.source_key AS source_key) keys ON EXISTS(
    SELECT 1 FROM json_each(e.snapshot_json,'$.questions') q WHERE json_extract(q.value,'$.sourceKey')=keys.source_key)
   WHERE a.submitted_at IS NOT NULL
 )) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_learning_question_tags_update;
CREATE TRIGGER journey_learning_question_tags_update AFTER UPDATE ON learning_question_tags WHEN OLD.source_key IS NOT NEW.source_key OR OLD.canonical_key IS NOT NEW.canonical_key OR OLD.skills_json IS NOT NEW.skills_json OR OLD.equivalence_key IS NOT NEW.equivalence_key OR OLD.difficulty IS NOT NEW.difficulty OR OLD.visual_json IS NOT NEW.visual_json BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT state.student_id AS student_id, 'rebuild' AS provider, 'policy' AS attempt_id FROM student_journey_state state
 WHERE state.student_id IN(
  SELECT e.student_id FROM learning_evidence e JOIN(SELECT OLD.source_key AS source_key UNION SELECT NEW.source_key AS source_key) keys ON e.source_key=keys.source_key
  UNION
  SELECT a.student_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id JOIN(SELECT OLD.source_key AS source_key UNION SELECT NEW.source_key AS source_key) keys
   ON substr(keys.source_key,1,8)='version:' AND i.question_version_id=CAST(substr(keys.source_key,9)AS INTEGER)
   WHERE a.status='submitted'
  UNION
  SELECT q.student_id FROM context_questions q JOIN(SELECT OLD.source_key AS source_key UNION SELECT NEW.source_key AS source_key) keys
   ON substr(keys.source_key,1,8)='context:' AND q.core_id=substr(keys.source_key,9)
   WHERE q.submitted_at IS NOT NULL
  UNION
  SELECT a.student_id FROM school_exam_attempts a JOIN student_journey_state cached ON cached.student_id=a.student_id
   JOIN(SELECT OLD.source_key AS source_key UNION SELECT NEW.source_key AS source_key) keys ON substr(keys.source_key,1,7)='school:'
   WHERE a.submitted_at IS NOT NULL AND EXISTS(
    SELECT 1 FROM json_each(a.snapshot,'$.questions') q WHERE json_extract(q.value,'$.id')=substr(keys.source_key,8))
  UNION
  SELECT a.student_id FROM learning_events e JOIN learning_event_attempts a ON a.event_id=e.id
   JOIN(SELECT OLD.source_key AS source_key UNION SELECT NEW.source_key AS source_key) keys ON EXISTS(
    SELECT 1 FROM json_each(e.snapshot_json,'$.questions') q WHERE json_extract(q.value,'$.sourceKey')=keys.source_key)
   WHERE a.submitted_at IS NOT NULL
 )) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_learning_skills_delete;
CREATE TRIGGER journey_learning_skills_delete AFTER DELETE ON learning_skills BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT state.student_id AS student_id, 'skill' AS provider, 'policy' AS attempt_id FROM student_journey_state state JOIN students s ON s.id=state.student_id
 WHERE coalesce(json_extract(state.payload_json,'$._projectionGrade'),s.grade_level) IN(OLD.grade)) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_learning_skills_insert;
CREATE TRIGGER journey_learning_skills_insert AFTER INSERT ON learning_skills BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT state.student_id AS student_id, 'skill' AS provider, 'policy' AS attempt_id FROM student_journey_state state JOIN students s ON s.id=state.student_id
 WHERE coalesce(json_extract(state.payload_json,'$._projectionGrade'),s.grade_level) IN(NEW.grade)) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_learning_skills_update;
CREATE TRIGGER journey_learning_skills_update AFTER UPDATE ON learning_skills BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT state.student_id AS student_id, 'skill' AS provider, 'policy' AS attempt_id FROM student_journey_state state JOIN students s ON s.id=state.student_id
 WHERE coalesce(json_extract(state.payload_json,'$._projectionGrade'),s.grade_level) IN(OLD.grade,NEW.grade)) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_native_semantics_delete;
CREATE TRIGGER journey_native_semantics_delete AFTER DELETE ON cdnc_question_versions_v1 BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT a.student_id AS student_id, 'main' AS provider, CAST(a.exam_id AS TEXT) AS attempt_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id=OLD.version_id AND a.status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_native_semantics_insert;
CREATE TRIGGER journey_native_semantics_insert AFTER INSERT ON cdnc_question_versions_v1 BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT a.student_id AS student_id, 'main' AS provider, CAST(a.exam_id AS TEXT) AS attempt_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id=NEW.version_id AND a.status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_native_semantics_update;
CREATE TRIGGER journey_native_semantics_update AFTER UPDATE ON cdnc_question_versions_v1 BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT a.student_id AS student_id, 'main' AS provider, CAST(a.exam_id AS TEXT) AS attempt_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id IN(OLD.version_id,NEW.version_id) AND a.status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_question_metadata;
CREATE TRIGGER journey_question_metadata AFTER UPDATE OF topic_id,grade_id ON questions BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT a.student_id AS student_id, 'main' AS provider, CAST(a.exam_id AS TEXT) AS attempt_id FROM question_versions v JOIN exam_items i ON i.question_version_id=v.id JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE v.question_id=NEW.id AND a.status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_retake_delete;
CREATE TRIGGER journey_retake_delete AFTER DELETE ON study_retakes BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'main' AS provider, CAST(OLD.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_retake_old;
CREATE TRIGGER journey_retake_old AFTER UPDATE ON study_retakes WHEN OLD.student_id IS NOT NEW.student_id OR OLD.exam_id IS NOT NEW.exam_id BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'main' AS provider, CAST(OLD.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_school_exam_attempts_delete;
CREATE TRIGGER journey_school_exam_attempts_delete AFTER DELETE ON school_exam_attempts WHEN OLD.submitted_at IS NOT NULL BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'school' AS provider, CAST(OLD.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_school_exam_attempts_insert;
CREATE TRIGGER journey_school_exam_attempts_insert AFTER INSERT ON school_exam_attempts WHEN NEW.submitted_at IS NOT NULL BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'school' AS provider, CAST(NEW.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_school_exam_attempts_update;
CREATE TRIGGER journey_school_exam_attempts_update AFTER UPDATE ON school_exam_attempts WHEN (NEW.submitted_at IS NOT NULL) OR (OLD.submitted_at IS NOT NULL) BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'school' AS provider, CAST(NEW.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'school' AS provider, CAST(OLD.id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_school_exam_retakes_v1_delete;
CREATE TRIGGER journey_school_exam_retakes_v1_delete AFTER DELETE ON school_exam_retakes_v1 BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'school' AS provider, CAST(OLD.attempt_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_school_exam_retakes_v1_insert;
CREATE TRIGGER journey_school_exam_retakes_v1_insert AFTER INSERT ON school_exam_retakes_v1 BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'school' AS provider, CAST(NEW.attempt_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_school_exam_retakes_v1_update;
CREATE TRIGGER journey_school_exam_retakes_v1_update AFTER UPDATE ON school_exam_retakes_v1 BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'school' AS provider, CAST(NEW.attempt_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_school_retake_delete;
CREATE TRIGGER journey_school_retake_delete AFTER DELETE ON school_exam_retakes_v1 BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'school' AS provider, OLD.attempt_id AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_school_retake_old;
CREATE TRIGGER journey_school_retake_old AFTER UPDATE ON school_exam_retakes_v1 WHEN OLD.student_id IS NOT NEW.student_id OR OLD.attempt_id IS NOT NEW.attempt_id BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'school' AS provider, OLD.attempt_id AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_student_insert;
CREATE TRIGGER journey_student_insert AFTER INSERT ON students BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.id AS student_id, 'rebuild' AS provider, CAST('new' AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_study_retakes_delete;
CREATE TRIGGER journey_study_retakes_delete AFTER DELETE ON study_retakes BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT OLD.student_id AS student_id, 'main' AS provider, CAST(OLD.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_study_retakes_insert;
CREATE TRIGGER journey_study_retakes_insert AFTER INSERT ON study_retakes BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'main' AS provider, CAST(NEW.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_study_retakes_update;
CREATE TRIGGER journey_study_retakes_update AFTER UPDATE ON study_retakes BEGIN INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT NEW.student_id AS student_id, 'main' AS provider, CAST(NEW.exam_id AS TEXT) AS attempt_id ) AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id); END;

DROP TRIGGER journey_topic_metadata;
CREATE TRIGGER journey_topic_metadata AFTER UPDATE OF title,client_key ON topics BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT a.student_id AS student_id, 'main' AS provider, CAST(a.exam_id AS TEXT) AS attempt_id FROM questions q JOIN question_versions v ON v.question_id=q.id JOIN exam_items i ON i.question_version_id=v.id JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE q.topic_id=NEW.id AND a.status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;

DROP TRIGGER journey_version_metadata;
CREATE TRIGGER journey_version_metadata AFTER UPDATE OF difficulty ON question_versions BEGIN
 INSERT INTO student_journey_dirty(student_id,provider,attempt_id)
 SELECT DISTINCT pending.student_id,pending.provider,pending.attempt_id
 FROM (SELECT a.student_id AS student_id, 'main' AS provider, CAST(a.exam_id AS TEXT) AS attempt_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id=NEW.id AND a.status='submitted') AS pending
 WHERE NOT EXISTS (SELECT 1 FROM student_journey_dirty AS queued
  WHERE queued.student_id=pending.student_id AND queued.provider=pending.provider
    AND queued.attempt_id=pending.attempt_id);
END;
