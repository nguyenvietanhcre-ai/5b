CREATE TABLE family_google_identities (
 subject TEXT PRIMARY KEY, family_id INTEGER NOT NULL UNIQUE REFERENCES family_accounts(id),
 email_at_link TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE family_google_flows (
 state_hash TEXT PRIMARY KEY, binding_hash TEXT NOT NULL, referral_code TEXT NOT NULL,
 consent_version TEXT NOT NULL, expires_at TEXT NOT NULL, consumed_at TEXT
);
