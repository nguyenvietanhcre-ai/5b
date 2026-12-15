"""Lossless native source conversion. Unsupported syntax stays in the source view."""
import re,json,hashlib,html
from pathlib import Path
from xml.sax.saxutils import escape
from functools import lru_cache

SYMBOLS={'times':'×','cdot':'·','div':':','ldots':'…','dots':'…','cdots':'⋯','vdots':'⋮','pi':'π','neq':'≠','leq':'≤','geq':'≥','star':'☆','bigstar':'★','blacksquare':'■','triangle':'△','circ':'°','quad':' ','qquad':' ','%':'%','{':'{','}':'}',',':' ',';':' ','!':' ',' ':' '}
def formula(source):
    pos=0
    def node(tag,inner):return '<'+tag+'>'+inner+'</'+tag+'>'
    def atom():
        nonlocal pos
        if pos>=len(source):raise ValueError('Missing formula atom')
        if source[pos]=='{':
            pos+=1;items,plain=sequence('}');return node('mrow',''.join(items)),plain
        if source[pos]=='\\':
            pos+=1;m=re.match(r'[A-Za-z]+|.',source[pos:])
            if not m:raise ValueError('Missing command')
            cmd=m[0];pos+=len(cmd)
            if cmd in ('left','right'):return '', ''
            if cmd in ('frac','dfrac'):
                a,ap=atom();b,bp=atom()
                group=lambda v:v.strip() if re.fullmatch(r'\s*[+-]?(?:\d+(?:[,.]\d+)?|[A-Za-z]+)\s*',v) else '('+v+')'
                return node('mfrac',a+b),group(ap)+'/'+group(bp)
            if cmd in ('text','mathrm','operatorname'):
                if pos>=len(source) or source[pos]!='{':raise ValueError('Missing text group')
                start=pos+1;depth=1;pos+=1
                while pos<len(source) and depth:
                    if source[pos]=='{':depth+=1
                    if source[pos]=='}':depth-=1
                    pos+=1
                if depth:raise ValueError('Unclosed text')
                value=source[start:pos-1]
                if any(x in value for x in '{}\\'):raise ValueError('Nested text syntax')
                return node('mtext',escape(value)),value
            if cmd=='sqrt':
                a,ap=atom();return node('msqrt',a),'√('+ap+')'
            if cmd in ('overline','underline'):
                a,ap=atom();return node('mover' if cmd=='overline' else 'munder',a+node('mo','¯' if cmd=='overline' else '_')),(''.join(c+'\u0305' for c in ap) if cmd=='overline' else ap)
            if cmd not in SYMBOLS:raise ValueError('Unsupported command: '+cmd)
            value=SYMBOLS[cmd];return node('mo',escape(value)),value
        char=source[pos]
        if char in '^_':raise ValueError('Script without base')
        match=re.match(r'\d+(?:[,.]\d+)*|[A-Za-zÀ-ỹ]+',source[pos:])
        if match:
            value=match[0];pos+=len(value);return node('mn' if value[0].isdigit() else 'mi',escape(value)),value
        pos+=1
        return node('mtext' if char.isspace() else 'mo',escape(char)),char
    def sequence(end=None):
        nonlocal pos
        nodes=[];texts=[]
        while pos<len(source):
            if end and source[pos]==end:pos+=1;return nodes,''.join(texts)
            if source[pos]=='}':raise ValueError('Unexpected brace')
            if source[pos] in '^_':
                if not nodes:raise ValueError('Missing script base')
                cmd=source[pos];pos+=1;a,ap=atom();nodes[-1]=node('msup' if cmd=='^' else 'msub',nodes[-1]+a);texts[-1]+=('^' if cmd=='^' else '_')+ap;continue
            a,ap=atom()
            # MathML visually separates a whole number and a stacked fraction.
            # Keep that boundary in accessible text and PDF fallbacks as well.
            if a.startswith('<mfrac>') and texts and re.search(r'\d$',texts[-1]):ap=' '+ap
            nodes.append(a);texts.append(ap)
        if end:raise ValueError('Unclosed group')
        return nodes,''.join(texts)
    nodes,plain=sequence()
    return {'type':'math','latex':source,'text':plain,'mathml':'<math xmlns="http://www.w3.org/1998/Math/MathML"><mrow>'+''.join(nodes)+'</mrow></math>'}

def blocks(value):
    # Source HTML contributes only an image reference; never execute source markup.
    def image_ref(match):
        from html.parser import HTMLParser
        class ImageTag(HTMLParser):
            attrs=None
            def handle_starttag(self,tag,attrs):
                if tag=='img':self.attrs=dict(attrs)
        parser=ImageTag();parser.feed(match[0]);attrs=parser.attrs or {}
        if not re.fullmatch(r'/exam-images/[\w.\-]+',attrs.get('src','')):raise ValueError('Unsupported image reference')
        return ' [Hình: '+attrs.get('alt','Hình trong đề')+'] '
    value=re.sub(r'<img\b[^>]*>',image_ref,value,flags=re.I)
    value=value.replace('$$','$').replace('**','')
    outside=re.sub(r'\$[^$]*\$','',value)
    if re.search(r'<\s*[A-Za-z/]',outside):raise ValueError('Unsupported rich source')
    lines=value.splitlines()
    if any(re.fullmatch(r'\s*\|?[ \t:|\-]+\|?\s*',line) and '-' in line and '|' in line for line in lines):
        result=[];prose=[];table=[]
        def flush():
            if table:
                result.append({'type':'element','tag':'table','children':[{'type':'element','tag':'tr','children':[{'type':'element','tag':'td','children':blocks(cell.strip())} for cell in row.strip().strip('|').split('|')]} for row in table]});table.clear()
        for line in lines:
            if line.strip().startswith('|') and line.strip().endswith('|'):
                if prose:result.extend(blocks('\n'.join(prose)));prose=[]
                if not ('-' in line and re.fullmatch(r'[\s:|\-]+',line)):table.append(line)
            else:flush();prose.append(line)
        flush()
        if prose:result.extend(blocks('\n'.join(prose)))
        return result
    value=re.sub(r'!\[([^\]]*)\]\((/exam-images/[^)]+)\)',r' [Hình: \1] ',value)
    if value.count('$')%2:raise ValueError('Unclosed math delimiter')
    result=[];start=0
    for match in re.finditer(r'\$([^$]+)\$',value):
        if match.start()>start:result.append({'type':'text','text':value[start:match.start()]})
        result.append(formula(match[1]));start=match.end()
    if start<len(value):result.append({'type':'text','text':value[start:]})
    if not result:result=[{'type':'text','text':value}]
    return result

def source_lines(content):
    allowed={'passage','prompt','questions','options','items'}
    if set(content)-allowed:raise ValueError('Unsupported source content keys: '+str(set(content)-allowed))
    result=[x for x in (content.get('passage'),content.get('prompt')) if x]
    for q in content.get('questions',[]):
        if q.get('prompt'):result.append(q['prompt'])
        result.extend(o['id']+'. '+o['content'] for o in q.get('options',[]))
    result.extend(o['id']+'. '+o['content'] for o in content.get('options',[]))
    for i,item in enumerate(content.get('items',[]),1):
        if isinstance(item,str):
            if not any(item in line for line in result):result.append(str(i)+'. '+item)
            continue
        if not isinstance(item,dict) or not isinstance(item.get('text'),str):raise ValueError('Unsupported source item')
        result.append(str(item.get('id',i))+'. '+item['text'])
    if not result:raise ValueError('Empty source')
    return result

@lru_cache(maxsize=1)
def catalogue():
    path=Path(__file__).with_name('school-exam-data')/'native-text-v1.json'
    return json.loads(path.read_text(encoding='utf-8'))['questions'] if path.exists() else {}

@lru_cache(maxsize=1)
def source_notes():
    path=Path(__file__).with_name('school-exam-data')/'native-text-v1.json'
    return json.loads(path.read_text(encoding='utf-8')).get('sourceNotes',{}) if path.exists() else {}

@lru_cache(maxsize=1)
def revision():
    path=Path(__file__).with_name('school-exam-data')/'native-text-v1.json'
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.exists() else 'source-view'

def apply(question,source_digest):
    entry=catalogue().get(question['id'])
    note=source_notes().get(question['id'])
    if note:
        if note['sourceDigest']!=source_digest:raise ValueError('Source issue pin mismatch')
        question['status']='source_issue';question['grading']={'mode':'manual'}
        question['source']={**question.get('source',{}),'sourceNote':note['reason']+' Câu này chưa chấm tự động.'}
        question['answer']='Chờ đối chiếu nguồn'
        question['method']='Đối chiếu dữ kiện trong đề gốc'
        question['steps']=[note['reason']]
        question['rationales']=[]
        for field in question.get('answerFields',[]):field['auto']=False
    if not entry:return
    if entry['sourceDigest']!=source_digest:raise ValueError('Native text pin mismatch')
    from .solution_presentation import plain
    original=question['id'];question['prompt']=[]
    for line in entry['blocks']:
        inline=[]
        for block in line:
            if block.get('tag')=='table':
                if inline:question['prompt'].append({'type':'element','tag':'p','children':inline});inline=[]
                question['prompt'].append(block)
            else:inline.append(block)
        if inline:question['prompt'].append({'type':'element','tag':'p','children':inline})
    question['problem']='\n'.join(plain(line) for line in entry['blocks'])
    question['nativePrompt']=entry['blocks'];question['nativeDiagrams']=entry.get('diagrams',[])
    question['nativeSource']={'version':1,'sourceQuestionId':entry['sourceQuestionId'],'contentSha256':entry['contentSha256'],'sourceDigest':source_digest,'conversion':entry.get('conversion','native-source-json'),'teacherReview':'pending','originalQuestionId':original}
