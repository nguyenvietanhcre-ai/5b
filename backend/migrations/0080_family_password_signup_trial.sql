ALTER TABLE family_devices ADD COLUMN parent_password_verified INTEGER NOT NULL DEFAULT 0 CHECK(parent_password_verified IN (0,1));

CREATE TABLE family_signup_trials_v1 (
  family_id INTEGER PRIMARY KEY REFERENCES family_accounts(id),
  student_id INTEGER UNIQUE REFERENCES students(id),
  starts_at TEXT NOT NULL,
  ends_at TEXT NOT NULL CHECK(ends_at>starts_at),
  allowances_json TEXT NOT NULL CHECK(json_valid(allowances_json)),
  policy_version TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE signup_trial_bank_v1 (
  id INTEGER PRIMARY KEY,
  version_id INTEGER NOT NULL REFERENCES question_versions(id),
  grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5),
  kind TEXT NOT NULL CHECK(kind IN ('question_advanced','question_thinking','exam_general','exam_school')),
  school_slug TEXT NOT NULL DEFAULT '',
  content_sha256 TEXT NOT NULL,
  approved INTEGER NOT NULL DEFAULT 0 CHECK(approved IN (0,1)),
  UNIQUE(version_id,kind,school_slug)
);
CREATE INDEX signup_trial_bank_scope ON signup_trial_bank_v1(grade,kind,school_slug,approved);
CREATE TABLE signup_trial_issues_v1 (
  id INTEGER PRIMARY KEY,
  family_id INTEGER NOT NULL REFERENCES family_signup_trials_v1(family_id),
  student_id INTEGER NOT NULL REFERENCES students(id),
  kind TEXT NOT NULL,
  request_key TEXT NOT NULL,
  criteria_json TEXT NOT NULL CHECK(json_valid(criteria_json)),
  exam_id INTEGER NOT NULL UNIQUE REFERENCES exams(id),
  quantity INTEGER NOT NULL CHECK(quantity>0),
  created_at TEXT NOT NULL,
  UNIQUE(student_id,kind,request_key)
);
CREATE TRIGGER signup_trial_issues_immutable_update BEFORE UPDATE ON signup_trial_issues_v1 BEGIN SELECT RAISE(ABORT,'Trial issues are immutable'); END;
CREATE TRIGGER signup_trial_issues_immutable_delete BEFORE DELETE ON signup_trial_issues_v1 BEGIN SELECT RAISE(ABORT,'Trial issues are immutable'); END;
