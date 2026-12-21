"""Explicit DML whose caller does not use identity, changes or result rows."""
def discard(db,statement,parameters=()):
    # A forwarding __getattr__ is not an opt-in: bypassing the wrapper's
    # execute could skip invalidation, namespace or access-policy checks.
    method=getattr(type(db),'execute_discard',None)
    if callable(method):method(db,statement,parameters)
    else:db.execute(statement,parameters)
    return None
