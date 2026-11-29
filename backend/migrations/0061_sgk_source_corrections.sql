CREATE TABLE sgk_editorial_patches(revision TEXT PRIMARY KEY,sha256 TEXT NOT NULL UNIQUE,base_sha256 TEXT NOT NULL,created_at TEXT NOT NULL);
