"""Small due-only background slices; foreground reads remain authoritative."""
import asyncio,logging
from . import platform_api as api,member_entitlements

def due_profiles():
    from .capacity_worker import _runtime
    from .practice_bootstrap import reader
    from types import SimpleNamespace
    with reader(SimpleNamespace(server=_runtime)) as db:
        return [r[0] for r in db.execute("SELECT m.student_id FROM entitlement_sync_state_v3 m JOIN students s ON s.id=m.student_id JOIN accounts a ON a.id=s.account_id WHERE m.next_due_at<=? AND s.status='active' AND a.status='active' AND a.deleted_at IS NULL ORDER BY m.next_due_at,m.student_id LIMIT 16",(api.stamp(),))]

def sync_due(runtime,ids):
    from .deployment_state import website_cutover_frozen
    from .entitlement_reconciliation import needs_sync
    if website_cutover_frozen():return
    with api.connect(runtime.capacity_writes,True) as db:
        if website_cutover_frozen():return
        for sid in ids:
            active=db.execute("SELECT 1 FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=? AND s.status='active' AND a.status='active' AND a.deleted_at IS NULL",(sid,)).fetchone()
            if active and needs_sync(db,sid):member_entitlements.sync(db,sid)

async def run(app):
    from .deployment_state import website_cutover_frozen
    while True:
        await asyncio.sleep(15)
        if website_cutover_frozen():continue
        try:
            from .process_pool_recovery import call as process_call
            ids=await process_call(app,'bootstrap_workers',due_profiles)
            for start in range(0,len(ids),4):
                subset=tuple(ids[start:start+4])
                from .sql_worker import Operation
                await app.clocks.submit(Operation('maintenance',subset),'maintenance')
        except asyncio.CancelledError:raise
        except Exception:logging.exception('Wallet maintenance deferred; foreground reconciliation remains enabled')
