-- Only tables verified empty and without runtime callers are retired.
-- Fail atomically if a retained installation contains data; never discard it.
-- Historical migrations remain intact for upgrades and fresh installations.
CREATE TABLE _db_retirement_guard_0091(ok INTEGER NOT NULL CHECK(ok=1));
INSERT INTO _db_retirement_guard_0091 VALUES(CASE WHEN
 EXISTS(SELECT 1 FROM child_referral_order_pins) OR
 EXISTS(SELECT 1 FROM family_replacement_pin_locks) OR
 EXISTS(SELECT 1 FROM source_paper_topics) OR
 EXISTS(SELECT 1 FROM source_papers) THEN 0 ELSE 1 END);
DROP TABLE source_paper_topics;
DROP TABLE source_papers;
DROP TABLE child_referral_order_pins;
DROP TABLE family_replacement_pin_locks;
DROP TABLE _db_retirement_guard_0091;
