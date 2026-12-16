-- Invalidate only retained attempts affected by an editorial/source correction.
CREATE TRIGGER journey_exam_metadata AFTER UPDATE OF title,grade_level,mode ON exams BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE exam_id=NEW.id AND status='submitted';
END;
CREATE TRIGGER journey_item_insert AFTER INSERT ON exam_items BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE exam_id=NEW.exam_id AND status='submitted';
END;
CREATE TRIGGER journey_item_update AFTER UPDATE ON exam_items BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE exam_id IN(OLD.exam_id,NEW.exam_id) AND status='submitted';
END;
CREATE TRIGGER journey_item_delete AFTER DELETE ON exam_items BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE exam_id=OLD.exam_id AND status='submitted';
END;
CREATE TRIGGER journey_version_metadata AFTER UPDATE OF difficulty ON question_versions BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT a.student_id,'main',CAST(a.exam_id AS TEXT) FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id=NEW.id AND a.status='submitted';
END;
CREATE TRIGGER journey_question_metadata AFTER UPDATE OF topic_id,grade_id ON questions BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT a.student_id,'main',CAST(a.exam_id AS TEXT) FROM question_versions v JOIN exam_items i ON i.question_version_id=v.id JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE v.question_id=NEW.id AND a.status='submitted';
END;
CREATE TRIGGER journey_topic_metadata AFTER UPDATE OF title,client_key ON topics BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT a.student_id,'main',CAST(a.exam_id AS TEXT) FROM questions q JOIN question_versions v ON v.question_id=q.id JOIN exam_items i ON i.question_version_id=v.id JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE q.topic_id=NEW.id AND a.status='submitted';
END;
CREATE TRIGGER journey_native_semantics_insert AFTER INSERT ON cdnc_question_versions_v1 BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT a.student_id,'main',CAST(a.exam_id AS TEXT) FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id=NEW.version_id AND a.status='submitted';
END;
CREATE TRIGGER journey_native_semantics_update AFTER UPDATE ON cdnc_question_versions_v1 BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT a.student_id,'main',CAST(a.exam_id AS TEXT) FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id IN(OLD.version_id,NEW.version_id) AND a.status='submitted';
END;
CREATE TRIGGER journey_native_semantics_delete AFTER DELETE ON cdnc_question_versions_v1 BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT a.student_id,'main',CAST(a.exam_id AS TEXT) FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE i.question_version_id=OLD.version_id AND a.status='submitted';
END;
CREATE TRIGGER journey_answer_old_owner AFTER UPDATE ON exam_answers WHEN OLD.attempt_id IS NOT NEW.attempt_id BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT student_id,'main',CAST(exam_id AS TEXT) FROM exam_attempts WHERE id=OLD.attempt_id AND status='submitted';
END;
CREATE TRIGGER journey_assistance_old_owner AFTER UPDATE ON learning_assistance WHEN OLD.student_id IS NOT NEW.student_id OR OLD.attempt_key IS NOT NEW.attempt_key BEGIN
 INSERT OR IGNORE INTO student_journey_dirty SELECT OLD.student_id,substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1),substr(OLD.attempt_key,instr(OLD.attempt_key,':')+1) WHERE substr(OLD.attempt_key,1,instr(OLD.attempt_key,':')-1)IN('main','school','event','context');
END;
CREATE TRIGGER journey_evidence_old_owner AFTER UPDATE ON learning_evidence WHEN OLD.student_id IS NOT NEW.student_id OR OLD.skill_id IS NOT NEW.skill_id BEGIN
 INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'skill',OLD.skill_id);
END;
CREATE TRIGGER journey_retake_old AFTER UPDATE ON study_retakes WHEN OLD.student_id IS NOT NEW.student_id OR OLD.exam_id IS NOT NEW.exam_id BEGIN
 INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'main',CAST(OLD.exam_id AS TEXT));
END;
CREATE TRIGGER journey_retake_delete AFTER DELETE ON study_retakes BEGIN
 INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'main',CAST(OLD.exam_id AS TEXT));
END;
CREATE TRIGGER journey_school_retake_old AFTER UPDATE ON school_exam_retakes_v1 WHEN OLD.student_id IS NOT NEW.student_id OR OLD.attempt_id IS NOT NEW.attempt_id BEGIN
 INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'school',OLD.attempt_id);
END;
CREATE TRIGGER journey_school_retake_delete AFTER DELETE ON school_exam_retakes_v1 BEGIN
 INSERT OR IGNORE INTO student_journey_dirty VALUES(OLD.student_id,'school',OLD.attempt_id);
END;
