"""Explicit DML whose caller does not use identity, changes or result rows."""
def discard(db,statement,parameters=()):
    method=getattr(db,'execute_discard',None)
    if callable(method):method(statement,parameters)
    else:db.execute(statement,parameters)
    return None
