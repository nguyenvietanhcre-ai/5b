-- Preserve all existing identities and years; record grade-only input explicitly.
ALTER TABLE family_children ADD COLUMN birth_year_source TEXT NOT NULL DEFAULT 'provided'
 CHECK(birth_year_source IN ('provided','grade_anchor'));
