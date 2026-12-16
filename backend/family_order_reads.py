"""Bounded read batches for orders already authorized by the caller.

Settlement POSTs keep their own live validation; this context is never reused
across requests or used to grant a payment, entitlement, refund or balance.
"""
from .platform_api import packed

SUBSCRIPTIONS='SELECT i.*,p.subscription_starts_at,p.subscription_ends_at,r.order_id read_reversal_id,r.created_at read_reversed_at,s.order_id read_period_id,s.starts_at read_starts_at,s.ends_at read_ends_at FROM family_cart_order_items i LEFT JOIN payment_orders p ON p.id=i.grant_order_id LEFT JOIN subscription_reversals_v4 r ON r.order_id=i.grant_order_id LEFT JOIN subscription_periods_v4 s ON s.order_id=i.grant_order_id '
PRODUCTS='SELECT i.*,p.id purchase_order_id FROM family_cart_product_order_items i LEFT JOIN payment_orders p ON p.family_cart_product_line_id=i.id '

def load(db,orders):
    values={'receipts':{},'subscriptions':{},'products':{}}
    ids=[order['id']for order in orders]
    for start in range(0,len(ids),70):
        chunk=packed(ids[start:start+70]);params=(chunk,)
        for row in db.execute(SUBSCRIPTIONS+'WHERE i.order_id IN(SELECT value FROM json_each(?)) ORDER BY i.order_id,i.student_id',params):values['subscriptions'].setdefault(row['order_id'],[]).append(row)
        for row in db.execute(PRODUCTS+'WHERE i.order_id IN(SELECT value FROM json_each(?)) ORDER BY i.order_id,i.student_id,i.type,i.product_key',params):values['products'].setdefault(row['order_id'],[]).append(row)
        sql="SELECT r.family_cart_order_id,r.amount,r.reason FROM payment_receipts r WHERE r.family_cart_order_id IN(SELECT value FROM json_each(?))AND r.status='review'AND r.reason NOT IN('receiver_unconfigured','wrong_receiver')AND r.id=(SELECT max(n.id)FROM payment_receipts n WHERE n.family_cart_order_id=r.family_cart_order_id AND n.status='review'AND n.reason NOT IN('receiver_unconfigured','wrong_receiver'))"
        for row in db.execute(sql,params):values['receipts'][row['family_cart_order_id']]=row
    return values
