"""Presentation-only omissions. Never rewrite stored lesson/question revisions."""
import re

RETRY = re.compile(r'^\s*Thử\s+lại(?:\s*[:：/–—-]|\s*$)', re.I)
CORE = re.compile(r'^\s*(?:(?:\d+[.)]\s*)?(?:Định hướng|Điểm mấu chốt|Bài giải)|Đáp\s*(?:số|án)|Kết\s*quả|Bước\s+\d+|Cách\s+\d+|Lưu\s*ý|Vì sao)', re.I)
INLINE = re.compile(r'(?<=[.!?;])\s+Thử\s+lại\s*[:：]', re.I)

def plain(value):
    if isinstance(value, list): return ''.join(map(plain, value))
    if isinstance(value, (str, int, float)): return str(value)
    if not isinstance(value, dict): return ''
    return str(value.get('text', value.get('latex', ''))) if value.get('type') in ('text', 'math') else plain(value.get('children', []))

def clean_text(value):
    result=[]; skipping=False; changed=False
    for line in value.replace('\r\n','\n').replace('\r','\n').split('\n'):
        if RETRY.match(line): skipping=True; changed=True; continue
        if skipping:
            if CORE.match(line): skipping=False
            else: continue
        trimmed=INLINE.split(line, maxsplit=1)[0]
        changed=changed or trimmed!=line
        line=trimmed
        result.append(line)
    return '\n'.join(result).rstrip() if changed else value

def without_retry(value):
    nodes=value if isinstance(value,list) else [value]
    result=[]; heading=0
    for node in nodes:
        tag=node.get('tag','') if isinstance(node,dict) else ''
        level=int(tag[1]) if re.fullmatch(r'h[1-6]',tag) else 0
        label=plain(node).strip()
        if heading:
            if level and level<=heading or CORE.match(label): heading=0
            else: continue
        children=node.get('children') if isinstance(node,dict) else None
        if RETRY.match(label) and '\n' in label and (isinstance(node,str) or isinstance(node,dict) and node.get('type')=='text'):
            cleaned=clean_text(node if isinstance(node,str) else node['text'])
            if cleaned:result.append(cleaned if isinstance(node,str) else {**node,'text':cleaned})
            continue
        # Containers may begin with a removed section and still hold later content.
        container=isinstance(children,list) and tag not in ('p','li','strong','b','em','i','span','h1','h2','h3','h4','h5','h6')
        if RETRY.match(label) and not container:
            heading=level or (7 if re.fullmatch(r'\s*Thử\s+lại\s*[:：]?\s*',label,re.I) else 0)
            continue
        if isinstance(node,str):
            cleaned=clean_text(node)
            if cleaned: result.append(cleaned)
        elif isinstance(node,dict) and node.get('type')=='text':
            cleaned=clean_text(node.get('text',''))
            if cleaned: result.append({**node,'text':cleaned})
        elif isinstance(children,list):
            cleaned=without_retry(children)
            if cleaned or not children: result.append({**node,'children':cleaned})
        else: result.append(node)
    return result

def sections(parts):
    result=[]
    for part in parts:
        if RETRY.match(part.get('title','')): continue
        clean=dict(part)
        for key in ('blocks','steps'):
            if key in clean: clean[key]=without_retry(clean[key])
        if 'text' in clean: clean['text']=clean_text(clean['text'])
        result.append(clean)
    return result

def lesson(value):
    if not value: return value
    return {**value,'overview':without_retry(value.get('overview',[])), 'sections':sections(value.get('sections',[]))}

def lines(value):
    """Separate prose and calculations without splitting decimals or ratios."""
    value=str(value).replace('\r\n','\n')
    value=re.sub(r'(?<=[A-Za-zÀ-ỹ]):[ \t]+(?=[(\d])',':\n',value)
    value=re.sub(r'(?<=[.;])[ \t]+(?=[A-ZĐÀ-Ỹ])','\n',value)
    return [part.strip() for part in value.split('\n') if part.strip()]
