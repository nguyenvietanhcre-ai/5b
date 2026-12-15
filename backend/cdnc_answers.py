"""Exact, bounded answer-group grading for imported CĐNC questions only."""
import json,re,unicodedata
from fractions import Fraction
from collections import Counter
from decimal import Decimal,InvalidOperation

MAX_SUBMISSION=20000
MAX_FIELD=500

def numeric(value):
    if isinstance(value,bool) or value is None:return None
    if isinstance(value,float):
        try:
            d=Decimal(str(value))
            if not d.is_finite():return None
            value=format(d,'f')
        except (ValueError,InvalidOperation):return None
    value=unicodedata.normalize('NFKC',str(value)).strip().replace('−','-')
    if len(value)>MAX_FIELD:return None
    mixed=re.fullmatch(r'([+-]?\d{1,40})\s+(\d{1,40})\s*/\s*(\d{1,40})',value)
    try:
        if mixed:
            whole=int(mixed[1]);part=Fraction(int(mixed[2]),int(mixed[3]))
            return Fraction(whole)+(-part if mixed[1].startswith('-') else part)
        if re.fullmatch(r'[+-]?\d{1,3}(?:[ \u00a0]\d{3})+(?:[.,]\d+)?',value):value=value.replace(' ','').replace('\u00a0','')
        value=re.sub(r'\s*/\s*','/',value).replace(',','.')
        if not re.fullmatch(r'[+-]?(?:\d{1,40}(?:\.\d{1,30})?|\.\d{1,30})(?:/[+-]?(?:\d{1,40}(?:\.\d{1,30})?|\.\d{1,30}))?',value):return None
        parts=value.split('/');a=Fraction(Decimal(parts[0]))
        return a/Fraction(Decimal(parts[1])) if len(parts)==2 else a
    except (ValueError,ZeroDivisionError,InvalidOperation,OverflowError):return None

def groups(rule):
    value=rule.get('nativeGroups')
    return value if isinstance(value,list) and value else None

def fields(native):return [f for g in native for f in g.get('inputs',[])]

def values(actual,native,*,partial=False):
    if not isinstance(actual,str) or len(actual)>MAX_SUBMISSION:raise ValueError('Đáp án không hợp lệ.')
    fs=fields(native);ids=[f['input_id'] for f in fs]
    if not ids or len(ids)>60 or len(ids)!=len(set(ids)):raise ValueError('Cấu trúc ô trả lời không hợp lệ.')
    if not actual.strip():return dict.fromkeys(ids,'')
    def unique(items):
        result={}
        for key,value in items:
            if key in result:raise ValueError('Ô trả lời bị trùng.')
            result[key]=value
        return result
    if len(ids)==1 and not actual.lstrip().startswith('{'):result={ids[0]:actual}
    else:
        try:result=json.loads(actual,object_pairs_hook=unique)
        except (ValueError,TypeError):raise ValueError('Hãy nhập đáp án vào đúng các ô trả lời.') from None
    if not isinstance(result,dict) or set(result)-set(ids) or (not partial and set(result)!=set(ids)):raise ValueError('Thiếu ô trả lời hoặc có ô không hợp lệ.')
    if any(not isinstance(v,str) or len(v)>MAX_FIELD for v in result.values()):raise ValueError('Đáp án mỗi ô tối đa 500 ký tự.')
    return {key:result.get(key,'') for key in ids}

def text(value,field):
    result=unicodedata.normalize('NFKC',str(value)).strip()
    return result if field.get('case_sensitive') is True else result.casefold()

def option_values(field):
    return [str(o.get('value',o.get('id',o.get('label','')))) if isinstance(o,dict) else str(o) for o in field.get('options',[])]

def key(value,field):
    if not str(value).strip():return None
    if field.get('input_type')=='number':
        n=numeric(value)
        if n is None:return None
        for bound,op in [('min',lambda a,b:a<b),('max',lambda a,b:a>b)]:
            if field.get(bound) is not None:
                limit=numeric(field[bound])
                if limit is None or op(n,limit):return None
        if field.get('integer_only') is True and n.denominator!=1:return None
        return ('number',n)
    if field.get('input_type')=='select':
        if str(value)not in option_values(field):return None
        return ('select',str(value))
    return ('text',text(value,field))

def expected_key(field):return key(field.get('expected_value',''),field)

def evaluate(actual,rule):
    native=groups(rule)
    if not native:return None
    try:given=values(actual,native)
    except ValueError:return {'correct':False,'ratio':Fraction(0),'groups':[]}
    checks=[];earned=Fraction(0);total=Fraction(0)
    for index,g in enumerate(native):
        fs=g.get('inputs',[]);weight=numeric(g.get('group_weight_ratio',1))
        if weight is None or weight<=0:return {'correct':False,'ratio':Fraction(0),'groups':[]}
        total+=weight
        expected=[expected_key(f) for f in fs];actual_keys=[key(given[f['input_id']],f) for f in fs]
        if g.get('match_mode')in ('unordered','unordered_set'):
            compatible=len({f.get('suffix_unit','') for f in fs})<=1 and len({f.get('input_type') for f in fs})<=1
            valid=compatible and bool(fs) and None not in expected and None not in actual_keys and Counter(expected)==Counter(actual_keys)
        else:valid=bool(fs) and None not in expected and None not in actual_keys and expected==actual_keys
        if valid:earned+=weight
        checks.append({'id':g.get('group_id','G'+str(index+1)),'correct':valid,'weight':str(weight)})
    return {'correct':bool(checks) and all(g['correct'] for g in checks),'ratio':earned/total if total else Fraction(0),'groups':checks}

def score_ratio(actual,rule):
    result=evaluate(actual,rule)
    return result['ratio'] if result is not None else None

def answer_text(rule):
    native=groups(rule)
    if not native:return str(rule.get('answer',''))
    return '; '.join((f.get('label')or g.get('label')or '')+': '+str(f.get('expected_value',''))+(' '+f['suffix_unit'] if f.get('suffix_unit')else '') for g in native for f in g.get('inputs',[]))
