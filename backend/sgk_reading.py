"""Plain-data reading layout. Never interprets question strings as HTML."""
import re

LABEL=re.compile(r'(?<!\w)(\((?:I{1,3}|IV|V|[1-4])\)|(?:I{1,3}|IV|V)[.):]|\([a-d]\))\s*')
def lines(text):
    text=str(text).replace('\r\n','\n').replace('\r','\n')
    # Workbook hard wraps inside sentences are not semantic paragraphs.
    text=re.sub(r'(?<=[^.!?:;\n])\n(?=[a-zà-ỹ])',' ',text)
    text=LABEL.sub(lambda m:'\n'+m[1]+' ',text)
    text=re.sub(r';\s*\n','\n',text)
    if LABEL.search(text):
        text=re.sub(r'(?<=[.!?;])\s+(?=(?:Chọn|Hỏi|Điền|Tìm|Ghép)\b)','\n',text)
    return [re.sub(r'[ \t]+',' ',x).strip() for x in text.split('\n') if x.strip()]

def format_stem(text):
    text='\n'.join(lines(text))
    text=re.sub(r'\bkhoanh\b','chọn',text,flags=re.I)
    # A single judgement/result has no ordering to explain.
    blanks=re.findall(r'\.{2,}|…+|□',text)
    if len(blanks)<=1:text=re.sub(r'\s*\(theo thứ tự\)','',text,flags=re.I)
    return text

def option_displays(stem,options):
    labels=[m[1].strip('().:') for m in LABEL.finditer(stem)]
    labels=list(dict.fromkeys(labels));result=[]
    for raw in options:
        value='\n'.join(lines(raw))
        parts=[x.strip() for x in raw.split(';')]
        if len(parts)==len(labels) and len(labels)>=2:
            if all(re.fullmatch(r'(?:Đúng|Sai|[+−-]?\d[\d /,.%²³a-zA-ZÀ-ỹ+-]*)',x,re.I) for x in parts) and not all(re.fullmatch(r'I{1,3}|IV|V',x) for x in parts):
                value='\n'.join(label+': '+part for label,part in zip(labels,parts))
        if len(parts)>=2 and all(re.fullmatch(r'I{1,3}|IV|V',x) for x in parts):value=' → '.join(parts)
        if re.search(r'ghép|tương ứng',stem,re.I) and len(parts)>=2 and all('→' in x or ':' in x for x in parts):value='\n'.join(parts)
        result.append(value)
    return result

def table_from(stem):
    """Only explicit tabular values are moved; no value is computed or inferred."""
    source=stem.splitlines();pipe=[(i,s) for i,s in enumerate(source) if '|' in s]
    if len(pipe)>=2:
        rows=[]
        for _,s in pipe:
            label,sep,values=s.partition(':')
            if not sep:return None
            rows.append([label.strip()]+[x.strip() for x in values.split('|')])
        if len({len(r) for r in rows})==1 and 2<=len(rows)<=6 and len(rows[0])<=7:
            rest=[s for i,s in enumerate(source) if i not in {j for j,_ in pipe}]
            return {'rows':rows,'header':True},'\n'.join(rest)
    if source and re.match(r'Bảng\b',source[0],re.I):
        data=[];indices=[]
        for i,s in enumerate(source[1:],1):
            entries=[p.strip().rstrip('.') for p in s.split(';')]
            if not entries or not all(re.fullmatch(r'[^:]{1,45}:\s*(?:[\d?,]+(?:\s+\d{3})*)(?:\s+[^:;]+)?',p) for p in entries):break
            data.extend([x.split(':',1)[0].strip(),x.split(':',1)[1].strip()] for x in entries);indices.append(i)
        if 2<=len(data)<=8:
            rest=[s for i,s in enumerate(source) if i not in indices]
            return {'rows':[['Đối tượng','Số liệu']]+data,'header':True},'\n'.join(rest)
    return None
