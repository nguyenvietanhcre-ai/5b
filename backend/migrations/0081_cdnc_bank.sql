-- User-authorized static CĐNC intake. Independent teacher review stays pending.
CREATE TABLE IF NOT EXISTS local_lesson_versions (
 content_key TEXT NOT NULL, revision INTEGER NOT NULL, payload_hash TEXT NOT NULL,
 payload_json TEXT NOT NULL, PRIMARY KEY(content_key,revision)
);
CREATE TABLE IF NOT EXISTS local_lesson_pins (
 version_id INTEGER PRIMARY KEY REFERENCES question_versions(id), content_key TEXT NOT NULL,
 lesson_revision INTEGER NOT NULL,
 FOREIGN KEY(content_key,lesson_revision) REFERENCES local_lesson_versions(content_key,revision)
);
CREATE TABLE IF NOT EXISTS local_lesson_assets (
 sha256 TEXT PRIMARY KEY, mime TEXT NOT NULL, payload BLOB NOT NULL
);
CREATE TABLE cdnc_bank_batches_v1 (
 batch_id TEXT PRIMARY KEY, manifest_sha256 TEXT NOT NULL CHECK(length(manifest_sha256)=64),
 authorization TEXT NOT NULL CHECK(authorization='user_authorized_import'),
 independent_teacher_review TEXT NOT NULL CHECK(independent_teacher_review='pending'),
 manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)), imported_at TEXT NOT NULL
);
CREATE TABLE cdnc_question_versions_v1 (
 version_id INTEGER PRIMARY KEY REFERENCES question_versions(id),
 source_question_id TEXT NOT NULL, source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),
 batch_id TEXT NOT NULL REFERENCES cdnc_bank_batches_v1(batch_id),
 sub_topic_code TEXT NOT NULL, practice_level TEXT NOT NULL CHECK(practice_level IN ('+1','+2','+3','+3+')),
 question_type TEXT NOT NULL CHECK(question_type IN ('ESSAY','FILL','MCQ','TRUE_FALSE')),
 web_mode TEXT NOT NULL, active_core INTEGER NOT NULL CHECK(active_core IN (0,1)),
 eligible INTEGER NOT NULL CHECK(eligible IN (0,1)), family_id TEXT NOT NULL,
 raw_json TEXT NOT NULL CHECK(json_valid(raw_json)), payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
 content_sha256 TEXT NOT NULL CHECK(length(content_sha256)=64),
 UNIQUE(source_question_id,source_sha256)
);
CREATE INDEX cdnc_bank_pool_v1 ON cdnc_question_versions_v1(eligible,sub_topic_code,practice_level,question_type,version_id);
CREATE TABLE cdnc_question_assets_v1 (
 version_id INTEGER NOT NULL REFERENCES cdnc_question_versions_v1(version_id),
 sha256 TEXT NOT NULL REFERENCES local_lesson_assets(sha256),
 role TEXT NOT NULL CHECK(role IN ('prompt','solution')), alt TEXT NOT NULL,
 PRIMARY KEY(version_id,sha256,role)
);
CREATE TRIGGER cdnc_question_metadata_immutable_v1 BEFORE UPDATE ON cdnc_question_versions_v1
 BEGIN SELECT RAISE(ABORT,'Create a new CĐNC question revision'); END;
CREATE TRIGGER cdnc_question_metadata_no_delete_v1 BEFORE DELETE ON cdnc_question_versions_v1
 BEGIN SELECT RAISE(ABORT,'Preserve CĐNC source history'); END;
CREATE TRIGGER cdnc_question_assets_immutable_v1 BEFORE UPDATE ON cdnc_question_assets_v1
 BEGIN SELECT RAISE(ABORT,'Create a new CĐNC asset revision'); END;
CREATE TRIGGER cdnc_question_assets_no_delete_v1 BEFORE DELETE ON cdnc_question_assets_v1
 BEGIN SELECT RAISE(ABORT,'Preserve CĐNC source assets'); END;
CREATE TRIGGER cdnc_batch_immutable_v1 BEFORE UPDATE ON cdnc_bank_batches_v1
 BEGIN SELECT RAISE(ABORT,'Create a new CĐNC source batch'); END;
