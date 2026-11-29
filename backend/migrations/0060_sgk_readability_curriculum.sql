CREATE TABLE sgk_editorial_batches (
 revision TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, source_sha256 TEXT NOT NULL,
 plan_json TEXT NOT NULL CHECK(json_valid(plan_json)), active INTEGER NOT NULL CHECK(active IN(0,1)), created_at TEXT NOT NULL);
CREATE TABLE sgk_editorial_versions (
 content_key TEXT NOT NULL REFERENCES sgk_free_questions(content_key), revision INTEGER NOT NULL,
 version_id INTEGER NOT NULL UNIQUE REFERENCES question_versions(id), base_version_id INTEGER NOT NULL REFERENCES question_versions(id),
 edition TEXT NOT NULL REFERENCES sgk_editorial_batches(revision), grade INTEGER NOT NULL,
 topic_key TEXT NOT NULL, source_level INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN('ready','quarantined')),
 pin_sha256 TEXT NOT NULL, metadata_json TEXT NOT NULL CHECK(json_valid(metadata_json)), image_sha TEXT REFERENCES sgk_free_assets(sha256),
 available_week INTEGER NOT NULL CHECK(available_week BETWEEN 1 AND 35), PRIMARY KEY(content_key,revision));
CREATE INDEX sgk_editorial_pool ON sgk_editorial_versions(edition,grade,status,available_week);
