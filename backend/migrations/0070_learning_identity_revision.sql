-- Canonical alias edits must invalidate prepared source identities too.
CREATE TRIGGER learning_identity_inventory_insert AFTER INSERT ON learning_question_tags BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER learning_identity_inventory_update AFTER UPDATE ON learning_question_tags BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER learning_identity_inventory_delete AFTER DELETE ON learning_question_tags BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
