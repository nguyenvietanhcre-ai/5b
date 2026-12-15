-- Append-only response versions share the original source, lesson and assets.
CREATE TABLE cdnc_response_variants_v1 (
 version_id INTEGER PRIMARY KEY REFERENCES cdnc_question_versions_v1(version_id),
 core_version_id INTEGER NOT NULL REFERENCES cdnc_question_versions_v1(version_id),
 variant_id TEXT NOT NULL, variant_sha256 TEXT NOT NULL,
 UNIQUE(core_version_id,variant_id,variant_sha256)
);
CREATE TABLE cdnc_response_defaults_v1 (
 core_id TEXT PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES cdnc_question_versions_v1(version_id)
);
CREATE INDEX cdnc_response_core_v1 ON cdnc_response_variants_v1(core_version_id);
CREATE TRIGGER cdnc_response_immutable_v1 BEFORE UPDATE ON cdnc_response_variants_v1
 BEGIN SELECT RAISE(ABORT,'Create a new response variant revision'); END;
CREATE TRIGGER cdnc_response_no_delete_v1 BEFORE DELETE ON cdnc_response_variants_v1
 BEGIN SELECT RAISE(ABORT,'Preserve response variant history'); END;
CREATE TRIGGER cdnc_response_default_insert_v1 AFTER INSERT ON cdnc_response_defaults_v1
 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER cdnc_response_default_update_v1 AFTER UPDATE ON cdnc_response_defaults_v1
 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
CREATE TRIGGER cdnc_response_default_delete_v1 AFTER DELETE ON cdnc_response_defaults_v1
 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;
