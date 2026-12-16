"""Stable subscription read contract across retained payment/legacy sources.

Ledger writes, confirmations, reversals, and financial snapshots remain in their
own modules. Consumers do not assemble competing copies of the same source SQL.
"""


def confirmed_periods(db,account_id,epoch):
    return db.execute('SELECT plan,starts_at,ends_at FROM subscriptions WHERE account_id=? AND ends_at>? ORDER BY starts_at',(account_id,epoch)).fetchall()


def future_edges(db,student_id,account_id):
    # Preserve the conservative source union: a revoked source can still be an
    # extra deadline, but cannot grant rights (the ledger decides authorization).
    return db.execute('SELECT starts_at,ends_at FROM entitlement_grants_v1 WHERE student_id=? UNION ALL SELECT starts_at,ends_at FROM access_entitlements WHERE account_id=? UNION ALL SELECT subscription_starts_at,subscription_ends_at FROM payment_orders WHERE account_id=? AND status=\'paid\' UNION ALL SELECT starts_at,ends_at FROM membership_legacy_periods_v1 WHERE student_id=? UNION ALL SELECT vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(student_id,account_id,account_id,student_id,account_id))
