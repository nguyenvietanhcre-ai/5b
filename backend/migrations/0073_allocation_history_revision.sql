-- Derived revision only. No existing attempt, question or wallet is rewritten.
-- Alias/source invalidation is already supplied by migrations 0068 and 0070.
CREATE TABLE allocation_history_revision_v4(student_id INTEGER PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,revision INTEGER NOT NULL);
CREATE TRIGGER allocation_history_attempt_insert AFTER INSERT ON exam_attempts BEGIN
 INSERT INTO allocation_history_revision_v4 VALUES(NEW.student_id,1) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_attempt_delete AFTER DELETE ON exam_attempts BEGIN
 INSERT INTO allocation_history_revision_v4 SELECT OLD.student_id,1 WHERE EXISTS(SELECT 1 FROM students WHERE id=OLD.student_id) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_attempt_update AFTER UPDATE OF student_id,exam_id ON exam_attempts WHEN OLD.student_id IS NOT NEW.student_id OR OLD.exam_id IS NOT NEW.exam_id BEGIN
 INSERT INTO allocation_history_revision_v4 VALUES(OLD.student_id,1) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
 INSERT INTO allocation_history_revision_v4 VALUES(NEW.student_id,1) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_item_insert AFTER INSERT ON exam_items BEGIN
 INSERT INTO allocation_history_revision_v4 SELECT student_id,1 FROM exam_attempts WHERE exam_id=NEW.exam_id GROUP BY student_id HAVING 1 ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_item_delete AFTER DELETE ON exam_items BEGIN
 INSERT INTO allocation_history_revision_v4 SELECT student_id,1 FROM exam_attempts WHERE exam_id=OLD.exam_id GROUP BY student_id HAVING 1 ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_item_update AFTER UPDATE ON exam_items BEGIN
 INSERT INTO allocation_history_revision_v4 SELECT student_id,1 FROM exam_attempts WHERE exam_id IN(OLD.exam_id,NEW.exam_id) GROUP BY student_id HAVING 1 ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_event_attempt_insert AFTER INSERT ON learning_event_attempts BEGIN
 INSERT INTO allocation_history_revision_v4 VALUES(NEW.student_id,1) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_event_attempt_delete AFTER DELETE ON learning_event_attempts BEGIN
 INSERT INTO allocation_history_revision_v4 SELECT OLD.student_id,1 WHERE EXISTS(SELECT 1 FROM students WHERE id=OLD.student_id) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_event_attempt_update AFTER UPDATE OF student_id,event_id ON learning_event_attempts BEGIN
 INSERT INTO allocation_history_revision_v4 VALUES(OLD.student_id,1) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
 INSERT INTO allocation_history_revision_v4 VALUES(NEW.student_id,1) ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER allocation_history_event_update AFTER UPDATE OF snapshot_json ON learning_events BEGIN
 INSERT INTO allocation_history_revision_v4 SELECT student_id,1 FROM learning_event_attempts WHERE event_id=NEW.id GROUP BY student_id HAVING 1 ON CONFLICT(student_id) DO UPDATE SET revision=revision+1;
END;
CREATE INDEX entitlement_sync_due_v4 ON entitlement_sync_state_v3(next_due_at,student_id);
CREATE TRIGGER annotation_source_curriculum_sample_batches_insert AFTER INSERT ON curriculum_sample_batches BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_batches_update AFTER UPDATE ON curriculum_sample_batches BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_batches_delete AFTER DELETE ON curriculum_sample_batches BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_versions_insert AFTER INSERT ON curriculum_sample_versions BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_versions_update AFTER UPDATE ON curriculum_sample_versions BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_versions_delete AFTER DELETE ON curriculum_sample_versions BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_assets_insert AFTER INSERT ON curriculum_sample_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_assets_update AFTER UPDATE ON curriculum_sample_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_curriculum_sample_assets_delete AFTER DELETE ON curriculum_sample_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_free_assets_insert AFTER INSERT ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_free_assets_update AFTER UPDATE ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_free_assets_delete AFTER DELETE ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_lesson_supplements_v1_insert AFTER INSERT ON sgk_lesson_supplements_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_lesson_supplements_v1_update AFTER UPDATE ON sgk_lesson_supplements_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_lesson_supplements_v1_delete AFTER DELETE ON sgk_lesson_supplements_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_lesson_supplement_batches_v1_insert AFTER INSERT ON sgk_lesson_supplement_batches_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_lesson_supplement_batches_v1_update AFTER UPDATE ON sgk_lesson_supplement_batches_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER annotation_source_sgk_lesson_supplement_batches_v1_delete AFTER DELETE ON sgk_lesson_supplement_batches_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
