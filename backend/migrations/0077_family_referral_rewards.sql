-- Parent-owned attribution and source-linked, reversible subscription rewards.
CREATE TABLE family_referral_codes_v4 (
 family_id INTEGER PRIMARY KEY REFERENCES family_accounts(id), code TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE family_referral_links_v4 (
 invitee_id INTEGER PRIMARY KEY REFERENCES family_accounts(id), inviter_id INTEGER NOT NULL REFERENCES family_accounts(id),
 code TEXT NOT NULL, created_at TEXT NOT NULL, CHECK(invitee_id<>inviter_id)
);
CREATE TRIGGER family_referral_links_keep_update BEFORE UPDATE ON family_referral_links_v4 BEGIN SELECT RAISE(ABORT,'Keep referral attribution'); END;
CREATE TRIGGER family_referral_links_keep_delete BEFORE DELETE ON family_referral_links_v4 BEGIN SELECT RAISE(ABORT,'Keep referral attribution'); END;
CREATE TABLE family_first_subscription_v4 (
 family_id INTEGER PRIMARY KEY REFERENCES family_accounts(id), order_id INTEGER NOT NULL UNIQUE REFERENCES payment_orders(id), created_at TEXT NOT NULL
);
-- Historical buyers are ineligible for a second first-purchase reward. No historic rewards are invented.
INSERT INTO family_first_subscription_v4
 SELECT family_id,id,coalesce(paid_at,created_at) FROM (
 SELECT c.family_id,p.*,row_number() OVER(PARTITION BY c.family_id ORDER BY coalesce(p.paid_at,p.created_at),p.id) AS rn
 FROM payment_orders p JOIN students s ON s.account_id=p.account_id JOIN family_children c ON c.student_id=s.id
 WHERE p.status='paid' AND p.kind='vip' AND p.purchase_type='subscription'
 ) WHERE rn=1;
CREATE TABLE family_referral_rewards_v4 (
 id INTEGER PRIMARY KEY, inviter_id INTEGER NOT NULL REFERENCES family_accounts(id), invitee_id INTEGER NOT NULL UNIQUE REFERENCES family_accounts(id),
 order_id INTEGER NOT NULL UNIQUE REFERENCES payment_orders(id), tier TEXT NOT NULL CHECK(tier IN('VIP','VIP+')),
 granted_at TEXT NOT NULL, student_id INTEGER REFERENCES students(id), applied_at TEXT, starts_at TEXT, ends_at TEXT, revoked_at TEXT,
 CHECK((student_id IS NULL AND applied_at IS NULL AND starts_at IS NULL AND ends_at IS NULL) OR
       (student_id IS NOT NULL AND applied_at IS NOT NULL AND starts_at IS NOT NULL AND ends_at>starts_at))
);
CREATE INDEX family_referral_rewards_owner ON family_referral_rewards_v4(inviter_id,id DESC);
CREATE INDEX family_referral_rewards_student ON family_referral_rewards_v4(student_id,revoked_at,starts_at,ends_at);
CREATE TABLE family_notices_v4 (
 id INTEGER PRIMARY KEY,family_id INTEGER NOT NULL REFERENCES family_accounts(id),event_key TEXT NOT NULL,
 title TEXT NOT NULL,body TEXT NOT NULL,created_at TEXT NOT NULL,read_at TEXT,UNIQUE(family_id,event_key)
);
CREATE INDEX family_notices_owner ON family_notices_v4(family_id,id DESC);
CREATE TABLE subscription_baselines_v4 (
 account_id INTEGER PRIMARY KEY REFERENCES accounts(id),vip_expires_at TEXT,vip_plus_expires_at TEXT,created_at TEXT NOT NULL
);
CREATE TABLE subscription_effects_v4 (
 order_id INTEGER PRIMARY KEY REFERENCES payment_orders(id),account_id INTEGER NOT NULL REFERENCES accounts(id),
 confirmed_at TEXT NOT NULL,tier TEXT NOT NULL CHECK(tier IN('VIP','VIP+')),months INTEGER NOT NULL,
 before_json TEXT NOT NULL,after_json TEXT NOT NULL
);
CREATE TABLE subscription_periods_v4 (
 order_id INTEGER PRIMARY KEY REFERENCES payment_orders(id),starts_at TEXT NOT NULL,ends_at TEXT NOT NULL CHECK(ends_at>starts_at)
);
CREATE TABLE subscription_reversals_v4 (
 order_id INTEGER PRIMARY KEY REFERENCES payment_orders(id),staff_id INTEGER NOT NULL REFERENCES staff_users(id),
 reason TEXT NOT NULL,created_at TEXT NOT NULL,before_json TEXT NOT NULL,after_json TEXT NOT NULL,reward_id INTEGER REFERENCES family_referral_rewards_v4(id)
);
CREATE TABLE subscription_requests_v4 (
 id INTEGER PRIMARY KEY,family_id INTEGER NOT NULL REFERENCES family_accounts(id),order_id INTEGER NOT NULL REFERENCES payment_orders(id),
 kind TEXT NOT NULL CHECK(kind IN('cancel','refund')),message TEXT NOT NULL,created_at TEXT NOT NULL,
 resolved_at TEXT,staff_id INTEGER REFERENCES staff_users(id),resolution TEXT,UNIQUE(family_id,order_id)
);
CREATE TABLE entitlement_revocations_v4 (
 id INTEGER PRIMARY KEY,grant_id INTEGER NOT NULL REFERENCES entitlement_grants_v1(id),event_key TEXT NOT NULL,
 quantity INTEGER NOT NULL CHECK(quantity>0),created_at TEXT NOT NULL,UNIQUE(grant_id,event_key)
);
CREATE TRIGGER entitlement_revocations_keep_update BEFORE UPDATE ON entitlement_revocations_v4 BEGIN SELECT RAISE(ABORT,'Keep entitlement reversal history'); END;
CREATE TRIGGER entitlement_revocations_keep_delete BEFORE DELETE ON entitlement_revocations_v4 BEGIN SELECT RAISE(ABORT,'Keep entitlement reversal history'); END;
CREATE TRIGGER entitlement_revocations_no_overdraft BEFORE INSERT ON entitlement_revocations_v4
 WHEN NEW.quantity+coalesce((SELECT sum(quantity) FROM entitlement_revocations_v4 WHERE grant_id=NEW.grant_id),0)+
 coalesce((SELECT sum(quantity) FROM entitlement_spends_v1 WHERE grant_id=NEW.grant_id),0)>(SELECT quantity FROM entitlement_grants_v1 WHERE id=NEW.grant_id)
 BEGIN SELECT RAISE(ABORT,'Cannot revoke spent entitlements'); END;
CREATE TRIGGER entitlement_spends_respect_reversal BEFORE INSERT ON entitlement_spends_v1
 WHEN NEW.quantity+coalesce((SELECT sum(quantity) FROM entitlement_revocations_v4 WHERE grant_id=NEW.grant_id),0)+
 coalesce((SELECT sum(quantity) FROM entitlement_spends_v1 WHERE grant_id=NEW.grant_id),0)>(SELECT quantity FROM entitlement_grants_v1 WHERE id=NEW.grant_id)
 BEGIN SELECT RAISE(ABORT,'Entitlement was revoked'); END;

CREATE TABLE family_prior_subscribers_v4(family_id INTEGER PRIMARY KEY REFERENCES family_accounts(id));
INSERT INTO family_prior_subscribers_v4 SELECT DISTINCT c.family_id FROM family_children c JOIN students s ON s.id=c.student_id JOIN vip_purchases p ON p.account_id=s.account_id;
CREATE TRIGGER family_first_subscription_keep_update BEFORE UPDATE ON family_first_subscription_v4 BEGIN SELECT RAISE(ABORT,'Keep first purchase'); END;
CREATE TRIGGER family_first_subscription_keep_delete BEFORE DELETE ON family_first_subscription_v4 BEGIN SELECT RAISE(ABORT,'Keep first purchase'); END;
CREATE TRIGGER subscription_baselines_keep_update BEFORE UPDATE ON subscription_baselines_v4 BEGIN SELECT RAISE(ABORT,'Keep subscription baseline'); END;
CREATE TRIGGER subscription_baselines_keep_delete BEFORE DELETE ON subscription_baselines_v4 BEGIN SELECT RAISE(ABORT,'Keep subscription baseline'); END;
CREATE TRIGGER subscription_effects_keep_update BEFORE UPDATE ON subscription_effects_v4 BEGIN SELECT RAISE(ABORT,'Keep subscription effect'); END;
CREATE TRIGGER subscription_effects_keep_delete BEFORE DELETE ON subscription_effects_v4 BEGIN SELECT RAISE(ABORT,'Keep subscription effect'); END;
CREATE TRIGGER subscription_reversals_keep_update BEFORE UPDATE ON subscription_reversals_v4 BEGIN SELECT RAISE(ABORT,'Keep reversal history'); END;
CREATE TRIGGER subscription_reversals_keep_delete BEFORE DELETE ON subscription_reversals_v4 BEGIN SELECT RAISE(ABORT,'Keep reversal history'); END;
CREATE TRIGGER family_referral_rewards_source_keep BEFORE UPDATE OF inviter_id,invitee_id,order_id,tier,granted_at ON family_referral_rewards_v4 BEGIN SELECT RAISE(ABORT,'Keep reward source'); END;
