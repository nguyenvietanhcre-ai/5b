-- Public lesson projections must follow linked media and immutable SVG assets.
CREATE INDEX class_assignments_session ON class_assignments(session_id,id);
CREATE TRIGGER practice_inventory_lesson_assets_insert AFTER INSERT ON lesson_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_lesson_assets_update AFTER UPDATE ON lesson_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_lesson_assets_delete AFTER DELETE ON lesson_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_media_assets_insert AFTER INSERT ON media_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_media_assets_update AFTER UPDATE ON media_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_media_assets_delete AFTER DELETE ON media_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_sgk_free_assets_insert AFTER INSERT ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_sgk_free_assets_update AFTER UPDATE ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER practice_inventory_sgk_free_assets_delete AFTER DELETE ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1;
