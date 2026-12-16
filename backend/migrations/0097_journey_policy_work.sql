-- Policy edits enqueue durable derived work; never regrade unrelated learners.
-- Keep first-time tag assignments correct even when no evidence existed before.
CREATE INDEX learning_evidence_source_v1 ON learning_evidence(source_key,student_id);
CREATE INDEX context_submitted_source_v1 ON context_questions(core_id,student_id) WHERE submitted_at IS NOT NULL;

DROP TRIGGER journey_learning_skills_insert;
CREATE TRIGGER journey_learning_skills_insert AFTER INSERT ON learning_skills BEGIN
 INSERT OR IGNORE INTO student_journey_dirty
 SELECT state.student_id,'skill','policy' FROM student_journey_state state JOIN students s ON s.id=state.student_id
 WHERE coalesce(json_extract(state.payload_json,'$._projectionGrade'),s.grade_level) IN(NEW.grade);
END;

DROP TRIGGER journey_learning_question_tags_insert;
CREATE TRIGGER journey_learning_question_tags_insert AFTER INSERT ON learning_question_tags BEGIN
 INSERT OR IGNORE INTO student_journey_dirty
 SELECT state.student_id,'rebuild','policy' FROM student_journey_state state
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
 );
END;

DROP TRIGGER journey_learning_skills_update;
CREATE TRIGGER journey_learning_skills_update AFTER UPDATE ON learning_skills BEGIN
 INSERT OR IGNORE INTO student_journey_dirty
 SELECT state.student_id,'skill','policy' FROM student_journey_state state JOIN students s ON s.id=state.student_id
 WHERE coalesce(json_extract(state.payload_json,'$._projectionGrade'),s.grade_level) IN(OLD.grade,NEW.grade);
END;

DROP TRIGGER journey_learning_question_tags_update;
CREATE TRIGGER journey_learning_question_tags_update AFTER UPDATE ON learning_question_tags WHEN OLD.source_key IS NOT NEW.source_key OR OLD.canonical_key IS NOT NEW.canonical_key OR OLD.skills_json IS NOT NEW.skills_json OR OLD.equivalence_key IS NOT NEW.equivalence_key OR OLD.difficulty IS NOT NEW.difficulty OR OLD.visual_json IS NOT NEW.visual_json BEGIN
 INSERT OR IGNORE INTO student_journey_dirty
 SELECT state.student_id,'rebuild','policy' FROM student_journey_state state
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
 );
END;

DROP TRIGGER journey_learning_skills_delete;
CREATE TRIGGER journey_learning_skills_delete AFTER DELETE ON learning_skills BEGIN
 INSERT OR IGNORE INTO student_journey_dirty
 SELECT state.student_id,'skill','policy' FROM student_journey_state state JOIN students s ON s.id=state.student_id
 WHERE coalesce(json_extract(state.payload_json,'$._projectionGrade'),s.grade_level) IN(OLD.grade);
END;

DROP TRIGGER journey_learning_question_tags_delete;
CREATE TRIGGER journey_learning_question_tags_delete AFTER DELETE ON learning_question_tags BEGIN
 INSERT OR IGNORE INTO student_journey_dirty
 SELECT state.student_id,'rebuild','policy' FROM student_journey_state state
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
 );
END;
