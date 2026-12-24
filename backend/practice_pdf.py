"""Native PDF rendering. No data access; only already-authorized snapshots."""
import base64,io,re
from pathlib import Path
from xml.sax.saxutils import escape
from . import platform_api as api

def ordered_questions(questions):
    return list(questions)

def render_pdf(document,*,include_solutions,frontend):
    from .solution_presentation import without_retry, lesson as present_lesson
    document={**document,'questions':ordered_questions(document['questions'])}
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,PageBreak,Image,Table,TableStyle,KeepTogether
        from reportlab.graphics import renderPDF
        from svglib.svglib import svg2rlg
    except ImportError as error:raise api.APIError('Máy chủ này chưa hỗ trợ PDF. Tải PDF hiện chỉ mở trên bản Python/Docker cục bộ.',503) from error
    frontend=Path(frontend);font=frontend/'print-art/DejaVuSans.ttf';bold_font=frontend/'print-art/DejaVuSans-Bold.ttf';watermark=frontend/'print-art/mam-sach-3d.png';logo=frontend/'5bmath-logo.svg'
    if not all(p.is_file() for p in [font,bold_font,watermark,logo]):raise api.APIError('Thiếu tài sản in chính thức; chưa tạo PDF.',503)
    if '5BPrint' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('5BPrint',str(font)))
    if '5BPrintBold' not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont('5BPrintBold',str(bold_font)))
    pdfmetrics.registerFontFamily('5BPrint',normal='5BPrint',bold='5BPrintBold',italic='5BPrint',boldItalic='5BPrintBold')
    green=colors.HexColor('#1F6248');dark=colors.HexColor('#203A32');apricot=colors.HexColor('#FFBE73');pale=colors.HexColor('#FFF9ED')
    body=ParagraphStyle('Body',fontName='5BPrint',fontSize=10.5,leading=16,textColor=dark,spaceAfter=6,splitLongWords=True)
    question_body=ParagraphStyle('QuestionBody',parent=body,fontName='5BPrintBold')
    question_mode=False
    small=ParagraphStyle('Small',parent=body,fontSize=8,leading=12,textColor=green)
    heading=ParagraphStyle('Heading',parent=body,fontName='5BPrintBold',fontSize=18,leading=24,spaceBefore=8,spaceAfter=10,keepWithNext=True,textColor=green)
    qhead=ParagraphStyle('Question',parent=heading,fontSize=11.5,leading=17,spaceBefore=13,spaceAfter=4)
    section=ParagraphStyle('Section',parent=qhead,fontSize=11,leading=17,spaceBefore=10,spaceAfter=7,backColor=pale,borderColor=colors.HexColor('#E5D8B9'),borderWidth=.4,borderPadding=5)
    answer_style=ParagraphStyle('Answer',parent=body,fontName='5BPrintBold',fontSize=11,leading=17,backColor=colors.HexColor('#EDF5E9'),borderColor=colors.HexColor('#AEC8AA'),borderWidth=.5,borderPadding=6,spaceBefore=7,spaceAfter=10,keepWithNext=True)
    code_style=ParagraphStyle('Code',parent=small,keepWithNext=True,spaceAfter=7)
    solution_note=ParagraphStyle('SolutionNote',parent=small,keepWithNext=True)
    story=[]
    def para(text,style=body):return Paragraph(escape(str(text)).replace('\n','<br/>'),style)
    def inline(value):
        if isinstance(value,list):
            result=''
            for item in value:
                # MathML visually separates a whole number from its stacked
                # fraction. Preserve that boundary in the text PDF fallback.
                if isinstance(item,dict) and item.get('type')=='math' and re.match(r'\\(?:d?frac)\{',item.get('latex','')) and re.search(r'\d$',result):result+=' '
                result+=inline(item)
            return result
        if isinstance(value,(str,int,float)):return escape(str(value)).replace('\n','<br/>')
        if not isinstance(value,dict):return ''
        if value.get('type') in ('text','math'):
            text=value.get('text',value.get('latex',''))
            if value.get('type')=='math' and value.get('latex'):
                # Re-derive display text for old snapshots too; never rewrite
                # saved answers or source content merely to print a mixed number.
                from .school_native_text import formula
                try:
                    from xml.etree import ElementTree
                    math=formula(value['latex']);text=math['text'];root=ElementTree.fromstring(math['mathml'])
                    def tag(node):return node.tag.rsplit('}',1)[-1]
                    supported={'math','mrow','mi','mn','mo','mtext','msup','msub','msubsup','mfrac','msqrt','mfenced'}
                    def atom(node):
                        children=list(node)
                        return tag(node)in ('mi','mn')or tag(node)in ('math','mrow')and len(children)==1 and atom(children[0])
                    def math_inline(node):
                        kind=tag(node);children=list(node)
                        if kind in ('mi','mn','mo','mtext'):return escape(''.join(node.itertext()))
                        parts=[math_inline(child)for child in children]
                        if kind=='msup'and len(parts)==2:return parts[0]+'<super>'+parts[1]+'</super>'
                        if kind=='msub'and len(parts)==2:return parts[0]+'<sub>'+parts[1]+'</sub>'
                        if kind=='msubsup'and len(parts)==3:return parts[0]+'<sub>'+parts[1]+'</sub><super>'+parts[2]+'</super>'
                        if kind=='mfrac'and len(parts)==2:return '/'.join(part if atom(child)else'('+part+')'for child,part in zip(children,parts))
                        if kind=='msqrt':return '√('+''.join(parts)+')'
                        if kind=='mfenced':return escape(node.get('open','('))+''.join(parts)+escape(node.get('close',')'))
                        joined=''
                        for index,(child,part)in enumerate(zip(children,parts)):
                            if tag(child)=='mfrac'and index:
                                previous=children[index-1];label=''.join(previous.itertext()).strip()
                                if tag(previous)=='mn'and re.fullmatch(r'\d+',label):joined+=' '
                                elif tag(previous)=='mo'and label in (':','÷','/'):part='('+part+')'
                            joined+=part
                        return joined
                    if all(tag(node)in supported for node in root.iter()):return math_inline(root)
                except ValueError:pass
            return escape(str(text)).replace('\n','<br/>')
        tag=value.get('tag');content=inline(value.get('children',[]))
        if tag in ('strong','b'):return '<b>'+content+'</b>'
        if tag in ('em','i'):return '<i>'+content+'</i>'
        return '<br/>' if tag=='br' else content
    def has_visual(value):
        if isinstance(value,list):return any(has_visual(x) for x in value)
        return isinstance(value,dict) and (value.get('type') in ('media','image','svg') or value.get('assetId') or value.get('asset_id') or any(has_visual(x) for x in value.get('children',[])))
    def prose(value,prefix=''):
        text=prefix+text_only(value)
        answer=bool(re.search(r'(^|[\n.;])\s*(?:Đáp\s*(?:số|án)|Kết\s*quả)\s*:',text,re.I))
        markup=inline(value)
        if not question_mode:
            markup=re.sub(r'(^|<br\s*/?>)(\s*)((?:Tiên quyết|Em thử nghĩ|Dễ nhầm|Thử lại|Vận dụng)(?:\s*:)?)' + r'(?=\s|$|<)',lambda m:m[1]+m[2]+'<b>'+m[3]+'</b>',markup,flags=re.I)
        return Paragraph(escape(prefix)+markup,question_body if question_mode else answer_style if answer else body)
    def drawing(data,width=460,height=245):
        image=svg2rlg(io.BytesIO(data))
        if image is None:raise api.APIError('Hình SVG không thể dựng đầy đủ trong PDF.',503)
        ratio=min(width/image.width,height/image.height,1);image.width*=ratio;image.height*=ratio;image.scale(ratio,ratio)
        # SVG diagrams retain vector geometry; use embedded Vietnamese font.
        def fonts(node):
            if hasattr(node,'fontName'):node.fontName='5BPrint'
            for child in getattr(node,'contents',[]):fonts(child)
        fonts(image);return image
    def media(asset,alt=''):
        raw=base64.b64decode(asset['data'])
        if asset['mime']=='image/svg+xml':result=[drawing(raw)]
        else:
            reader=ImageReader(io.BytesIO(raw));w,h=reader.getSize();ratio=min(460/w,245/h,1);result=[Image(io.BytesIO(raw),width=w*ratio,height=h*ratio)]
        if alt:result.append(para(alt,small))
        return result+[Spacer(1,5)]
    def rich(value,assets):
        if value is None:return []
        if isinstance(value,list):
            result=[];run=[]
            def is_inline(node):
                return isinstance(node,(str,int,float))or isinstance(node,dict)and(node.get('type')in ('text','math')or node.get('tag')in ('strong','b','em','i','span','br'))and not has_visual(node)
            def has_math(node):
                if isinstance(node,list):return any(has_math(child)for child in node)
                return isinstance(node,dict)and(node.get('type')=='math'or any(has_math(child)for child in node.get('children',[])))
            def flush():
                if not run:return
                if not has_math(run):
                    for node in run:result.extend(rich(node,assets))
                else:
                    # Flat native AST siblings compose one source paragraph;
                    # fragments never become independent display paragraphs.
                    paragraph=[]
                    def emit():
                        if text_only(paragraph).strip():result.append(prose(list(paragraph)))
                        paragraph.clear()
                    for node in run:
                        text=node.get('text','')if isinstance(node,dict)and node.get('type')=='text'else str(node)if isinstance(node,(str,int,float))else None
                        if text is None:paragraph.append(node);continue
                        text=text.replace('\r\n','\n').replace('\r','\n')
                        for part in re.split(r'(\n[ \t]*\n+)',text):
                            if re.fullmatch(r'\n[ \t]*\n+',part or ''):emit()
                            elif part:paragraph.append({'type':'text','text':part})
                    emit()
                run.clear()
            for v in value:
                if is_inline(v):run.append(v)
                else:flush();result.extend(rich(v,assets))
            flush()
            return result
        if isinstance(value,(str,int,float)):return [prose(value)]
        if not isinstance(value,dict):return []
        kind=value.get('type');tag=value.get('tag')
        if kind=='media':
            asset=assets.get(value.get('sha256'))
            if not asset:raise api.APIError('Thiếu hình đúng phiên bản để in.',503)
            return media(asset,value.get('alt',''))
        if kind in ('image','svg') or value.get('assetId') or value.get('asset_id'):
            key='legacy:'+str(value.get('assetId',value.get('asset_id',value.get('id',''))));asset=assets.get(key)
            if not asset:raise api.APIError('Thiếu hình câu hỏi để in.',503)
            return media(asset,value.get('alt',asset.get('alt','')))
        if kind=='text':
            from .solution_presentation import lines
            return [prose({'type':'text','text':part}) for part in (lines(value.get('text','')) if not question_mode else [value.get('text','')]) if part]
        if kind=='math':return [prose(value)]
        children=value.get('children',[])
        if tag=='table':
            def rows(nodes):
                result=[]
                for n in nodes:
                    if n.get('tag')=='tr':result.append(n)
                    elif isinstance(n,dict):result.extend(rows(n.get('children',[])))
                return result
            data=[]
            for row in rows(children):data.append([rich(cell.get('children',[]),assets) or [para('')] for cell in row.get('children',[]) if cell.get('tag') in ('td','th')])
            if not data:return []
            count=max(map(len,data));data=[row+[[]]*(count-len(row)) for row in data];table=Table(data,colWidths=[460/count]*count,hAlign='LEFT');table.setStyle(TableStyle([('GRID',(0,0),(-1,-1),.5,colors.HexColor('#cbd9c9')),('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),pale),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7)]));return [table,Spacer(1,8)]
        if tag in ('h3','h4'):return [para(text_only(children),section)]
        if tag in ('p','strong','b','em','i','span') and not has_visual(children):return [prose(value)]
        if tag in ('ol','ul'):
            result=[]
            for n,child in enumerate(children):
                if isinstance(child,dict) and child.get('tag')=='li':
                    if has_visual(child):result.extend(rich(child.get('children',[]),assets))
                    else:result.append(prose(child.get('children',[]),str(n+1)+'. ' if tag=='ol' else '• '))
                else:result.extend(rich(child,assets))
            return result
        if tag=='br':return [Spacer(1,4)]
        return rich(children,assets)
    def text_only(value):
        if isinstance(value,list):return ''.join(text_only(x) for x in value)
        if isinstance(value,(str,int,float)):return str(value)
        if isinstance(value,dict):return str(value.get('text',value.get('latex',''))) if value.get('type') in ('text','math') else text_only(value.get('children',[]))
        return ''
    logo_drawing=svg2rlg(str(logo));logo_ratio=116/logo_drawing.width;logo_drawing.scale(logo_ratio,logo_ratio)
    def page(canvas,doc):
        width,height=A4;canvas.saveState();canvas.setFillAlpha(.065);image=ImageReader(str(watermark));iw,ih=image.getSize();h=400;w=h*iw/ih;canvas.drawImage(image,(width-w)/2,(height-h)/2,width=w,height=h,mask='auto');canvas.restoreState()
        canvas.saveState();renderPDF.draw(logo_drawing,canvas,36,height-57);canvas.setFont('5BPrint',8);canvas.setFillColor(green);canvas.drawRightString(width-36,height-32,'PHIẾU LUYỆN TẬP TOÁN');canvas.drawRightString(width-36,height-45,'Khối '+str(document['grade'])+' | '+('Có lời giải' if include_solutions else 'Đề để in'))
        canvas.setStrokeColor(apricot);canvas.setLineWidth(1);canvas.line(36,height-65,width-36,height-65)
        canvas.setStrokeColor(colors.HexColor('#cbd9c9'));canvas.line(36,49,width-36,49);canvas.setFont('5BPrint',6.8);canvas.setFillColor(dark)
        contacts=[('Website: 5bmath.vn','https://5bmath.vn/'),('Facebook: facebook.com/5bmath','https://www.facebook.com/5bmath'),('Zalo: 0984 763 971','https://zalo.me/0984763971')]
        x=36
        for label,url in contacts:
            canvas.drawString(x,36,label);w=pdfmetrics.stringWidth(label,'5BPrint',6.8);canvas.linkURL(url,(x,34,x+w,44),relative=0);x+=w+15
        canvas.setFont('5BPrint',7);canvas.drawString(36,23,'5BMath - Gieo Mầm Toán | Mã câu giữ đúng phiên bản đã nhận.');canvas.drawRightString(width-36,23,'Trang '+str(doc.page));canvas.restoreState()
    story.extend([para(document['title'],heading),para('Mã đề: '+str(document['examCode'])+' | '+str(len(document['questions']))+' câu',small),para('Mã câu tra cứu thuộc hồ sơ đã tạo đề trên 5BMath.',small),Spacer(1,8)])
    from .practice_assessment import point_label
    labels=[point_label(item.get('maxPoints'))if item.get('maxPoints')is not None else None for item in document['questions']]
    def part_points(item):
        from .cdnc_answers import numeric
        groups=item['payload'].get('answerGroups')or []
        maximum=numeric(item.get('maxPoints'));ratios=[numeric(g.get('group_weight_ratio',1))for g in groups]
        if len(groups)<2 or maximum is None or any(r is None or r<=0 for r in ratios):return []
        return [(str(g.get('label')or 'Ý '+str(i+1)),point_label(float(maximum*r/sum(ratios))))for i,(g,r)in enumerate(zip(groups,ratios))]
    parts=[part_points(item)for item in document['questions']]
    uniform=bool(labels)and labels[0]is not None and len(set(labels))==1 and not any(len({v for _,v in group})>1 for group in parts)
    if uniform:story.append(para('Mỗi câu '+labels[0]+' điểm.',small))
    def points_suffix(index):return ' ('+labels[index]+' điểm)'if labels[index]is not None and not uniform else ''
    for n,item in enumerate(document['questions'],1):
        question_start=len(story)
        q=item['payload'];topic=q['topicTitle'];topic='' if re.fullmatch(r'[a-z0-9_.-]+',topic) else topic
        story.extend([para('Câu '+str(n)+points_suffix(n-1)+(' · '+topic if topic else ''),qhead),para('Mã tra cứu: '+item['code'],code_style)])
        if parts[n-1]:story.append(para('Điểm từng ý: '+' · '.join(label+': '+value+' điểm'for label,value in parts[n-1]),small))
        question_mode=True
        story.extend(rich(q['prompt'],q['assets']))
        if not q['prompt']:story.append(para(q['text'],question_body))
        question_mode=False
        if q['responseMode']=='choice':
            for index,option in enumerate(q['options']):story.append(para(chr(65+index)+'. '+option))
        elif q.get('answerFields'):
            for field in q['answerFields']:
                options=field.get('options',[])
                choices=' / '.join(str(o.get('label',o.get('value','')))if isinstance(o,dict)else str(o)for o in options)
                story.append(para((field.get('label')or 'Đáp số')+': '+('Chọn: '+choices if field.get('kind')=='select'else '................................')+(' '+field['unit']if field.get('unit')else '')))
            layout=q.get('pdfLayout')or {};lines=layout.get('answer_lines',4)
            lines=max(0,min(24,lines if type(lines)is int else 4))
            if lines:story.append(para('Bài giải:',section))
            for _ in range(lines):story.extend([Spacer(1,5),para('.....................................................................................................................')])
            if layout.get('require_drawing_box'):story.extend([para('Hình vẽ:',section),Spacer(1,75)])
        else:story.extend([para('Bài làm: ........................................................................................................'),Spacer(1,12),para('.....................................................................................................................')])
        story[question_start:]=[KeepTogether(story[question_start:])]
    if include_solutions:
        story.extend([PageBreak(),para('Giải tóm tắt'if document.get('solutionMode')=='summary'else'Lời giải chi tiết',heading),para('Lời giải để ôn tập và đối chiếu.',solution_note)])
        for n,item in enumerate(document['questions'],1):
            solution_start=len(story)
            q=item['payload'];answer=str(q['answer']).strip()
            if not re.match(r'^(?:Đáp\s*(?:án|số)|Kết\s*quả)\s*[:：]',answer,re.I):answer='Đáp án: '+answer
            story.extend([para('Câu '+str(n)+points_suffix(n-1)+' · '+item['code'],qhead),para(answer,answer_style)])
            lesson=present_lesson(q.get('lesson'))
            if lesson:
                opening=rich(lesson.get('overview',[]),q['assets'])
                for flow in opening:
                    if isinstance(flow,Paragraph):flow.style=ParagraphStyle('Opening',parent=flow.style,keepWithNext=True)
                    else:flow.keepWithNext=True
                story.extend(opening)
                for index,part in enumerate(lesson.get('sections',[]),1):story.append(para(('' if lesson.get('solutionMode')=='summary' else str(index)+'. ')+part['title'],section));story.extend(rich(part.get('blocks',[]),q['assets']))
            else:
                if q['thinking']:story.append(para('Gợi ý đã lưu',section));story.extend(rich(without_retry(q['thinking']),q['assets']))
                story.append(para('Các bước giải đã lưu',section));story.extend(rich(without_retry(q['steps']),q['assets']))
            # Keep headings with their first content, while long reference
            # solutions split naturally instead of leaving a title-only page.
    buf=io.BytesIO();doc=SimpleDocTemplate(buf,pagesize=A4,rightMargin=36,leftMargin=36,topMargin=83,bottomMargin=64,title='5BMath - '+document['title'],author='5BMath',subject='Phiếu luyện tập có mã tra cứu phiên bản',pageCompression=1)
    doc.build(story,onFirstPage=page,onLaterPages=page)
    return buf.getvalue()
