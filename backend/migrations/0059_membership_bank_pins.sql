ALTER TABLE member_bank_levels_v1 ADD COLUMN content_sha256 TEXT NOT NULL DEFAULT ''
 CHECK(length(content_sha256) IN (0,64));
