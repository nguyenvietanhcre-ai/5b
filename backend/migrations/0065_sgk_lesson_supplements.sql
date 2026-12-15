CREATE TABLE sgk_lesson_supplement_batches_v1 (
 batch_key TEXT PRIMARY KEY,
 sha256 TEXT NOT NULL,
 authorization TEXT NOT NULL CHECK(authorization='user-confirmed-localhost'),
 teacher_review TEXT NOT NULL CHECK(teacher_review='pending'),
 created_at TEXT NOT NULL
);
CREATE TABLE sgk_lesson_supplements_v1 (
 content_key TEXT PRIMARY KEY,
 version_id INTEGER NOT NULL UNIQUE REFERENCES question_versions(id),
 grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5),
 topic_key TEXT NOT NULL,
 source_level INTEGER NOT NULL CHECK(source_level=0),
 status TEXT NOT NULL CHECK(status='ready'),
 pin_sha256 TEXT NOT NULL,
 metadata_json TEXT NOT NULL CHECK(json_valid(metadata_json)),
 image_sha TEXT REFERENCES sgk_free_assets(sha256),
 lesson_key TEXT NOT NULL,
 batch_key TEXT NOT NULL REFERENCES sgk_lesson_supplement_batches_v1(batch_key)
);
CREATE INDEX sgk_lesson_supplement_lesson ON sgk_lesson_supplements_v1(grade,lesson_key);
