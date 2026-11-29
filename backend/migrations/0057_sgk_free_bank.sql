CREATE TABLE sgk_free_batches (
 revision TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, authorization TEXT NOT NULL,
 teacher_review TEXT NOT NULL, active INTEGER NOT NULL CHECK(active IN (0,1)), imported_at TEXT NOT NULL);
CREATE TABLE sgk_free_source_rows (
 source_key TEXT PRIMARY KEY, batch_revision TEXT NOT NULL REFERENCES sgk_free_batches(revision),
 grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5), source_row INTEGER NOT NULL,
 canonical_key TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('ready','alias','quarantined')),
 reason TEXT NOT NULL, source_json TEXT NOT NULL CHECK(json_valid(source_json)));
CREATE TABLE sgk_free_assets (
 sha256 TEXT PRIMARY KEY, mime TEXT NOT NULL CHECK(mime='image/svg+xml'), payload BLOB NOT NULL,
 alt TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
 scene_json TEXT NOT NULL CHECK(json_valid(scene_json)));
CREATE TABLE sgk_free_questions (
 content_key TEXT PRIMARY KEY, batch_revision TEXT NOT NULL REFERENCES sgk_free_batches(revision),
 version_id INTEGER NOT NULL UNIQUE REFERENCES question_versions(id),
 grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5), topic_key TEXT NOT NULL,
 source_level INTEGER NOT NULL CHECK(source_level IN (-1,0,1)),
 status TEXT NOT NULL CHECK(status IN ('ready','quarantined')),
 pin_sha256 TEXT NOT NULL, metadata_json TEXT NOT NULL CHECK(json_valid(metadata_json)),
 image_sha TEXT REFERENCES sgk_free_assets(sha256));
CREATE INDEX sgk_free_grade_pool ON sgk_free_questions(grade,status,source_level,topic_key);
