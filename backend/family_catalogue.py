"""Read-only cart catalogue; source scans must never monopolize the writer."""
from . import platform_api as api, family_accounts as family
from .practice_bootstrap import reader, identity


def principal(handler, db):
    row=family._row(handler,db)
    if not row:raise api.APIError('Hãy đăng nhập tài khoản gia đình.',401)
    family._context(handler,row,required=True)
    family._require(row,full=True)
    from .learning_update import membership
    children=family._children(db,row)
    signature=tuple((c['student_id'],c['account_id'],family.child_grade(c),
                     membership(db,family._mapped(db,row,c))) for c in children)
    from .practice_preparation import revision
    from .system_settings import settings
    return row,children,(identity(row,None),signature,revision(db),settings(db)['practice_open'])


def read(handler):
    from .family_cart import _catalogue
    from .purchased_credits import balance
    import sqlite3
    # The process worker owns this lease. No family-device/ledger mutation is
    # needed to list products; expired/revoked devices fail the normal guard.
    with reader(handler) as db:
        row,children,owner=principal(handler,db)
        from urllib.parse import parse_qs,urlsplit
        query=parse_qs(urlsplit(handler.path).query);raw=query.get('childId',[])
        sid=None
        if raw:
            if len(raw)!=1 or not raw[0].isdigit() or int(raw[0])not in {c['student_id']for c in children}:raise api.APIError('Hồ sơ không thuộc gia đình.',403)
            sid=int(raw[0])
        from .read_memo import ReadMemo
        result=_catalogue(ReadMemo(db),row,None,student_id=sid) if sid is not None else _catalogue(ReadMemo(db),row,None)
    # A long source scan cannot release data for a revoked parent, changed
    # profile/tier, withdrawn source or deleted child. Refresh wallet balances
    # from this new snapshot, without repeating the source scan.
    with reader(handler) as db:
        row,children,current=principal(handler,db)
        if current!=owner:raise family.access_changed('Hồ sơ hoặc quyền vừa thay đổi. Hãy tải lại.')
        for child in children:
            if sid is not None and child['student_id']!=sid:continue
            try:values=balance(db,child['student_id'])
            except (api.APIError,sqlite3.Error,OSError):
                values={'questionsRemaining':None,'examsRemaining':None,'expiresAt':None}
            result['balances'][str(child['student_id'])]=values
    return result,200
