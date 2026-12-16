-- Compact native-store projection. Original attempts and grants remain authoritative.
CREATE TABLE student_journey_external (
 student_id INTEGER PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
 mapped_student_id INTEGER NOT NULL,
 invalidated INTEGER NOT NULL DEFAULT 1 CHECK(invalidated IN(0,1)),
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
);
CREATE TRIGGER journey_external_tags_insert AFTER INSERT ON learning_question_tags BEGIN UPDATE student_journey_external SET invalidated=1 WHERE invalidated=0; END;
CREATE TRIGGER journey_external_tags_update AFTER UPDATE ON learning_question_tags BEGIN UPDATE student_journey_external SET invalidated=1 WHERE invalidated=0; END;
CREATE TRIGGER journey_external_tags_delete AFTER DELETE ON learning_question_tags BEGIN UPDATE student_journey_external SET invalidated=1 WHERE invalidated=0; END;
CREATE TRIGGER journey_external_skills_insert AFTER INSERT ON learning_skills BEGIN UPDATE student_journey_external SET invalidated=1 WHERE invalidated=0; END;
CREATE TRIGGER journey_external_skills_update AFTER UPDATE ON learning_skills BEGIN UPDATE student_journey_external SET invalidated=1 WHERE invalidated=0; END;
CREATE TRIGGER journey_external_skills_delete AFTER DELETE ON learning_skills BEGIN UPDATE student_journey_external SET invalidated=1 WHERE invalidated=0; END;
CREATE TRIGGER journey_external_assistance_insert AFTER INSERT ON learning_assistance WHEN NEW.attempt_key LIKE 'pilot:%' BEGIN UPDATE student_journey_external SET invalidated=1 WHERE student_id=NEW.student_id AND invalidated=0; END;
CREATE TRIGGER journey_external_assistance_update AFTER UPDATE ON learning_assistance BEGIN UPDATE student_journey_external SET invalidated=1 WHERE student_id IN(OLD.student_id,NEW.student_id) AND invalidated=0; END;
CREATE TRIGGER journey_external_assistance_delete AFTER DELETE ON learning_assistance WHEN OLD.attempt_key LIKE 'pilot:%' BEGIN UPDATE student_journey_external SET invalidated=1 WHERE student_id=OLD.student_id AND invalidated=0; END;
