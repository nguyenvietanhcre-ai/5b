CREATE TABLE public_metadata_snapshots_v1(
 source_identity TEXT NOT NULL, generation INTEGER NOT NULL, tag TEXT NOT NULL,
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json)), created_at TEXT NOT NULL,
 PRIMARY KEY(source_identity,generation,tag)
);
CREATE TRIGGER public_metadata_access_policy_insert AFTER INSERT ON question_access_policy BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_access_policy_update AFTER UPDATE ON question_access_policy BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_access_policy_delete AFTER DELETE ON question_access_policy BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_labels_insert AFTER INSERT ON question_access_labels BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_labels_update AFTER UPDATE ON question_access_labels BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_labels_delete AFTER DELETE ON question_access_labels BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_legacy_insert AFTER INSERT ON question_access_legacy BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_legacy_update AFTER UPDATE ON question_access_legacy BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_legacy_delete AFTER DELETE ON question_access_legacy BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_settings_insert AFTER INSERT ON system_settings BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_settings_update AFTER UPDATE ON system_settings BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_settings_delete AFTER DELETE ON system_settings BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_withdrawal_insert AFTER INSERT ON question_withdrawals_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_withdrawal_update AFTER UPDATE ON question_withdrawals_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_withdrawal_delete AFTER DELETE ON question_withdrawals_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_native_insert AFTER INSERT ON cdnc_question_versions_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER public_metadata_response_insert AFTER INSERT ON cdnc_response_variants_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
