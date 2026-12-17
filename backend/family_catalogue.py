"""Read-only cart catalogue; source scans must never monopolize the writer."""
from . import platform_api as api, family_accounts as family
from .practice_bootstrap import reader, identity


def principal(handler, db,student_id=None):
    row=family._row(handler,db)
    if not row:raise api.APIError('Hãy đăng nhập tài khoản gia đình.',401)
    family._context(handler,row,required=True)
    family._require(row,full=True)
    from .learning_update import memberships
    children=family._children(db,row,identity=student_id)
    if student_id is not None and not children:raise api.APIError('Hồ sơ không thuộc gia đình.',403)
    tiers=memberships(db,children)
    signature=tuple((c['student_id'],c['account_id'],family.child_grade(c),
                     tiers[c['account_id']]) for c in children)
    from .practice_preparation import revision
    from .system_settings import settings
    return row,children,(identity(row,None),signature,revision(db),settings(db)['practice_open'])


def read(handler):
    from .family_cart import _catalogue
    from .purchased_credits import balances
    import sqlite3
    from urllib.parse import parse_qs,urlsplit
    query=parse_qs(urlsplit(handler.path).query);raw=query.get('childId',[]);sid=None
    if raw:
        if len(raw)!=1 or not raw[0].isdigit()or not 0<int(raw[0])<2**63:raise api.APIError('Hồ sơ không thuộc gia đình.',403)
        sid=int(raw[0])
    # The process worker owns this lease. No family-device/ledger mutation is
    # needed to list products; expired/revoked devices fail the normal guard.
    with reader(handler) as db:
        row,children,owner=principal(handler,db,sid)
        from .read_memo import ReadMemo
        result=_catalogue(ReadMemo(db),row,None,student_id=sid) if sid is not None else _catalogue(ReadMemo(db),row,None)
    # A long source scan cannot release data for a revoked parent, changed
    # profile/tier, withdrawn source or deleted child. Refresh wallet balances
    # from this new snapshot, without repeating the source scan.
    with reader(handler) as db:
        row,children,current=principal(handler,db,sid)
        if current!=owner:raise family.access_changed('Hồ sơ hoặc quyền vừa thay đổi. Hãy tải lại.')
        try:current_balances=balances(db,[c['student_id']for c in children])
        except(api.APIError,sqlite3.Error,OSError):current_balances={}
        for child in children:
            if sid is not None and child['student_id']!=sid:continue
            values=current_balances.get(child['student_id'])or{'questionsRemaining':None,'examsRemaining':None,'expiresAt':None}
            result['balances'][str(child['student_id'])]=values
    return result,200
