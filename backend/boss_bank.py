"""Reviewed boss-question revisions; never return answers in player views."""
import hashlib
import json
import re
from . import platform_api as api
from .answers import requires_choice, validate_choices, validate_rule
from .boss_core import MAX_QUESTIONS, validate_bank
from .staff_api import require_admin, audit


def validate(document):
    if not isinstance(document, dict) or set(document) != {'revision','questions'}:
        raise api.APIError('Tệp cần đúng hai trường revision và questions.')
    revision = document['revision']
    if not isinstance(revision,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',revision):
        raise api.APIError('Mã phiên bản nguồn câu không hợp lệ.')
    try:
        questions = validate_bank(document['questions'])
        counts = {grade:0 for grade in range(1,6)}
        for q in questions:
            if type(q.get('revision')) is not int or q['revision']<1 or len(q['text'])>10000:
                raise ValueError('Mỗi câu cần phiên bản hợp lệ và nội dung tối đa 10.000 ký tự.')
            if q['responseMode']=='typed':
                if requires_choice({**q,'prompt':q.get('prompt',q['text'])}):
                    raise ValueError('Câu nhiều ý cần bốn phương án đầy đủ.')
                validate_rule(q['answer'],q.get('answerKind','number'))
            else:
                validate_choices(q['answer'],q['options'],q.get('choiceRationales'),q.get('answerTargets'))
            counts[q['grade']]+=1
        if not any(count >= MAX_QUESTIONS for count in counts.values()):
            raise ValueError('Cần tối thiểu 30 câu đã duyệt cho ít nhất một khối.')
    except (ValueError,TypeError) as error:
        raise api.APIError(str(error)) from error
    payload=api.packed(document)
    if len(payload.encode('utf-8'))>4_000_000:raise api.APIError('Nguồn câu vượt 4 MB.')
    fingerprint=hashlib.sha256(json.dumps(document,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()
    return revision,fingerprint,payload,counts


def activate(db,user,document):
    """Staff admin explicitly attests review. Caller owns one writer transaction."""
    require_admin(user)
    revision,digest,payload,counts=validate(document)
    old=db.execute('SELECT sha256 FROM boss_banks WHERE revision=?',(revision,)).fetchone()
    if old and old['sha256']!=digest:raise api.APIError('Phiên bản đã tồn tại với nội dung khác.',409)
    db.execute('UPDATE boss_banks SET active=0 WHERE active=1')
    db.execute('INSERT OR IGNORE INTO boss_banks(revision,sha256,payload_json,reviewed_by,reviewed_at,active) VALUES (?,?,?,?,?,0)',
               (revision,digest,payload,user['id'],api.stamp()))
    db.execute('UPDATE boss_banks SET active=1 WHERE revision=?',(revision,))
    audit(db,user,'boss_bank_activate','boss_bank',revision,'Duyệt phiên bản nguồn câu boss '+digest[:16])
    return {'revision':revision,'sha256':digest,'counts':counts,'readyGrades':[g for g,n in counts.items() if n>=MAX_QUESTIONS]}
