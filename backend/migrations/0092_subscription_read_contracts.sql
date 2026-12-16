-- Canonical read contracts. Ledger/receipt/history rows remain the source data.
CREATE VIEW subscriptions AS
 SELECT p.id AS order_id,p.account_id,p.subscription_plan AS plan,
        coalesce(c.starts_at,p.subscription_starts_at) AS starts_at,
        coalesce(c.ends_at,p.subscription_ends_at) AS ends_at
 FROM payment_orders p LEFT JOIN subscription_periods_v4 c ON c.order_id=p.id
 WHERE p.status='paid' AND p.kind='vip' AND p.purchase_type='subscription'
   AND p.subscription_starts_at IS NOT NULL
   AND NOT EXISTS(SELECT 1 FROM subscription_reversals_v4 r WHERE r.order_id=p.id);
CREATE VIEW entitlements AS
 SELECT g.id,g.student_id,g.kind,g.source_key,g.quantity,g.starts_at,g.ends_at,
        g.quantity-coalesce((SELECT sum(s.quantity) FROM entitlement_spends_v1 s WHERE s.grant_id=g.id),0)
          -coalesce((SELECT sum(r.quantity) FROM entitlement_revocations_v4 r WHERE r.grant_id=g.id),0) AS remaining
 FROM entitlement_grants_v1 g;
