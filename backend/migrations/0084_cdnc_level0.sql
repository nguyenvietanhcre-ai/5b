-- Add difficulty0 while preserving every row, column, FK, index and immutability trigger.

PRAGMA defer_foreign_keys=ON;

CREATE TABLE member_bank_levels_v1_level0 (
 version_id INTEGER PRIMARY KEY REFERENCES question_versions(id),
 level INTEGER NOT NULL CHECK(level BETWEEN 1 AND 5),
 approved INTEGER NOT NULL CHECK(approved IN (0,1)),
 reviewed_by TEXT NOT NULL CHECK(length(reviewed_by)>0),
 source TEXT NOT NULL CHECK(length(source)>0)
, content_sha256 TEXT NOT NULL DEFAULT ''
 CHECK(length(content_sha256) IN (0,64)), practice_level TEXT CHECK(practice_level IN ('0','+1','+2','+3','+3+')));

CREATE TEMP TABLE member_bank_levels_v1_saved AS SELECT * FROM member_bank_levels_v1;

DROP TABLE member_bank_levels_v1;

ALTER TABLE member_bank_levels_v1_level0 RENAME TO member_bank_levels_v1;

INSERT INTO member_bank_levels_v1 SELECT * FROM member_bank_levels_v1_saved;

DROP TABLE member_bank_levels_v1_saved;

CREATE TRIGGER practice_inventory_member_bank_levels_v1_insert AFTER INSERT ON member_bank_levels_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;

CREATE TRIGGER practice_inventory_member_bank_levels_v1_update AFTER UPDATE ON member_bank_levels_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;

CREATE TRIGGER practice_inventory_member_bank_levels_v1_delete AFTER DELETE ON member_bank_levels_v1 BEGIN UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1; END;

CREATE TABLE cdnc_question_versions_v1_level0 (
 version_id INTEGER PRIMARY KEY REFERENCES question_versions(id),
 source_question_id TEXT NOT NULL, source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),
 batch_id TEXT NOT NULL REFERENCES cdnc_bank_batches_v1(batch_id),
 sub_topic_code TEXT NOT NULL, practice_level TEXT NOT NULL CHECK(practice_level IN ('0','+1','+2','+3','+3+')),
 question_type TEXT NOT NULL CHECK(question_type IN ('ESSAY','FILL','MCQ','TRUE_FALSE')),
 web_mode TEXT NOT NULL, active_core INTEGER NOT NULL CHECK(active_core IN (0,1)),
 eligible INTEGER NOT NULL CHECK(eligible IN (0,1)), family_id TEXT NOT NULL,
 raw_json TEXT NOT NULL CHECK(json_valid(raw_json)), payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
 content_sha256 TEXT NOT NULL CHECK(length(content_sha256)=64),
 UNIQUE(source_question_id,source_sha256)
);

CREATE TEMP TABLE cdnc_question_versions_v1_saved AS SELECT * FROM cdnc_question_versions_v1;

DROP TABLE cdnc_question_versions_v1;

ALTER TABLE cdnc_question_versions_v1_level0 RENAME TO cdnc_question_versions_v1;

INSERT INTO cdnc_question_versions_v1 SELECT * FROM cdnc_question_versions_v1_saved;

DROP TABLE cdnc_question_versions_v1_saved;

CREATE INDEX cdnc_bank_pool_v1 ON cdnc_question_versions_v1(eligible,sub_topic_code,practice_level,question_type,version_id);

CREATE TRIGGER cdnc_question_metadata_immutable_v1 BEFORE UPDATE ON cdnc_question_versions_v1
 BEGIN SELECT RAISE(ABORT,'Create a new CĐNC question revision'); END;

CREATE TRIGGER cdnc_question_metadata_no_delete_v1 BEFORE DELETE ON cdnc_question_versions_v1
 BEGIN SELECT RAISE(ABORT,'Preserve CĐNC source history'); END;
