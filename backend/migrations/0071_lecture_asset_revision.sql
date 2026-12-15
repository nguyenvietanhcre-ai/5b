-- Invalidate only public lesson assets; no learner data or balances cached.
CREATE TRIGGER lesson_asset_inventory_media_assets_insert AFTER INSERT ON media_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_media_assets_update AFTER UPDATE ON media_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_media_assets_delete AFTER DELETE ON media_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_lesson_assets_insert AFTER INSERT ON lesson_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_lesson_assets_update AFTER UPDATE ON lesson_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_lesson_assets_delete AFTER DELETE ON lesson_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_sgk_free_assets_insert AFTER INSERT ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_sgk_free_assets_update AFTER UPDATE ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER lesson_asset_inventory_sgk_free_assets_delete AFTER DELETE ON sgk_free_assets BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
