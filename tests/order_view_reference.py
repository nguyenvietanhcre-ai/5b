"""Frozen pre-optimization order presentation (b93a43) for parity QA."""
import json
from backend.family_cart import payments,_money_observed,_product_order_lines,settlement_problem,_order_lines,_item

def order_view(db, order):
    receipt = _money_observed(db, order['id'])
    status = 'review' if order['status'] != 'paid' and receipt else order['status']
    fulfillment = {'paid': 'granted', 'cancelled': 'cancelled'}.get(order['status'], status)
    products = _product_order_lines(db, order['id'])
    blocked = settlement_problem(db, order) if products and status == 'pending' else None
    base = payments.order_view({**dict(order), 'status': 'review' if blocked else status})
    items = []
    for line in _order_lines(db, order['id']):
        stored = json.loads(line['item_json'])
        item = _item(line['student_id'], 'subscription', 'subscription', stored['plan'], stored['amount'])
        item.update(stored, subscriptionStartsAt=line['subscription_starts_at'],
                    subscriptionEndsAt=line['subscription_ends_at'], fulfillmentStatus=fulfillment)
        if line['grant_order_id']:
            reversal=db.execute('SELECT created_at FROM subscription_reversals_v4 WHERE order_id=?',(line['grant_order_id'],)).fetchone()
            projection=db.execute('SELECT starts_at,ends_at FROM subscription_periods_v4 WHERE order_id=?',(line['grant_order_id'],)).fetchone()
            if reversal:item.update(fulfillmentStatus='reversed',subscriptionReversedAt=reversal[0])
            elif projection:item.update(subscriptionStartsAt=projection[0],subscriptionEndsAt=projection[1])
        item.pop('monthlyPrice', None)
        items.append(item)
    for line in products:
        item = dict(json.loads(line['item_json']), fulfillmentStatus=fulfillment)
        if order['status'] == 'paid':
            item['fulfilledAt'] = line['applied_at']
            if line['type'] == 'tuition':
                item['paidAt'] = line['applied_at']
            if line['purchase_order_id'] is not None:
                item['purchaseOrderId'] = line['purchase_order_id']
        items.append(item)
    visible = ('id', 'reference', 'amount', 'created_at', 'paid_at', 'bank', 'bankAccount', 'bankName',
               'qrUrl', 'automationEnabled', 'checkoutSnapshot')
    return {**{key: base[key] for key in visible}, 'status': status, 'currency': 'VND', 'items': items,
            'fulfillmentStatus': fulfillment, 'checkoutBlocked': bool(blocked),
            'paymentReceived': bool(receipt or status == 'paid'),
            'receivedAmount': order['amount'] if status == 'paid' else receipt['amount'] if receipt else None,
            'reviewReason': payments.REASONS.get(receipt['reason'] if receipt else blocked),
            'reviewReasonCode': receipt['reason'] if receipt else blocked}
