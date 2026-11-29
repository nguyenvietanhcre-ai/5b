"""Rebuild only the reference appendix from the attempt's pinned paper snapshot."""
import html, io, threading
from functools import wraps
from pathlib import Path
from .solution_presentation import without_retry, clean_text
_RENDER_LOCK=threading.RLock()
def _locked(fn):
    @wraps(fn)
    def call(*args,**kwargs):
        with _RENDER_LOCK:return fn(*args,**kwargs)
    return call

@_locked
def render(paper, original):
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    assets=Path(__file__).resolve().parents[1]/'frontend/print-art'
    for name,file in [('5BSchool','DejaVuSans.ttf'),('5BSchoolBold','DejaVuSans-Bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(assets/file)))
    body=ParagraphStyle('SchoolBody',fontName='5BSchool',fontSize=10,leading=15,spaceAfter=7,textColor='#203A32')
    head=ParagraphStyle('SchoolHead',parent=body,fontName='5BSchoolBold',fontSize=13,leading=18,spaceBefore=12,spaceAfter=8,keepWithNext=True,textColor='#1F6248')
    story=[]
    def para(text,style=body):
        if text:story.append(Paragraph(html.escape(str(text)).replace('\n','<br/>'),style))
    def frame(title,texts,color):
        rows=[[Paragraph(html.escape(title),head)]]+[[Paragraph(html.escape(str(t)).replace('\n','<br/>'),body)] for t in texts if t]
        box=Table(rows,colWidths=[523],splitByRow=1)
        box.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),color),('BOX',(0,0),(-1,-1),.6,'#9ab5a7'),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
        story.extend([box,Spacer(1,9)])
    para('5BMath — Lời giải tham khảo',head);para(paper['title']);para(paper.get('review',''))
    for q in paper['questions']:
        para(q['label']+(' — Gốc: '+q['originalLabel'] if q.get('originalLabel') else ''),head)
        if q.get('status','solved')!='solved':para('CẦN ĐỐI CHIẾU NGUỒN — Không chấm tự động câu này.')
        frame('1. Định hướng tư duy',['Em thử nghĩ: '+clean_text(q.get('method',''))+' giúp liên hệ những dữ kiện nào trong đề?'],'#eef6ed')
        frame('2. Điểm mấu chốt',[clean_text(q.get('method',''))],'#fff0d8')
        frame('3. Bài giải chi tiết',[*without_retry(q.get('steps',[])),'Đáp số / kết luận: '+q['answer'],*[chr(65+i)+': '+r for i,r in enumerate(q.get('rationales') or [])]],'#ffffff')
        story.append(Spacer(1,5))
    def footer(canvas,doc):
        canvas.setFont('5BSchool',8);canvas.drawString(36,22,'5BMath • Lời giải tham khảo • Chờ giáo viên thẩm định');canvas.drawRightString(559,22,str(doc.page))
    appendix=io.BytesIO()
    SimpleDocTemplate(appendix,pagesize=(595.28,841.89),rightMargin=36,leftMargin=36,topMargin=36,bottomMargin=38,title='5BMath — '+paper['title'],author='5BMath').build(story,onFirstPage=footer,onLaterPages=footer)
    writer=PdfWriter()
    readers=[PdfReader(io.BytesIO(data)) for data in (original,appendix.getvalue())]
    for reader in readers:
        for page in reader.pages:writer.add_page(page)
    result=io.BytesIO();writer.write(result);return result.getvalue()


@_locked
def render_questions(paper,read_file):
    """Compact, source-pinned print flow matching the attempt's learning order."""
    from PIL import Image as PILImage
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Image,KeepTogether
    assets=Path(__file__).resolve().parents[1]/'frontend/print-art'
    for name,file in [('5BSchool','DejaVuSans.ttf'),('5BSchoolBold','DejaVuSans-Bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(assets/file)))
    body=ParagraphStyle('LearningQuestion',fontName='5BSchool',fontSize=10,leading=14,spaceAfter=7,textColor='#203A32')
    heading=ParagraphStyle('LearningHeading',parent=body,fontName='5BSchoolBold',fontSize=11,leading=16,spaceBefore=10,keepWithNext=True,textColor='#1F6248')
    title=ParagraphStyle('LearningTitle',parent=heading,fontSize=14,leading=19)
    story=[];buffers=[]
    def para(text,style=body):return Paragraph(html.escape(str(text)).replace('\n','<br/>'),style)
    story.extend([para('5BMath — Đề luyện theo trường',title),para(paper['title']),para('Sắp xếp từ dễ đến khó; giữ đầy đủ '+str(len(paper['questions']))+' vị trí câu/ý nguồn. Số câu gốc được ghi để đối chiếu.')])
    if paper.get('source',{}).get('partial'):story.append(para('Bản trích, chưa đủ đề: chỉ gồm các câu có trong tài liệu.'))
    section=None
    for q in paper['questions']:
        question_start=len(story)
        if q['section']!=section:
            section=q['section'];story.append(para('Phần 2 — Trình bày lập luận' if section=='written' else 'Phần 1 — Nhập đáp án',title))
        story.append(para(q['label']+' — Gốc: '+q['originalLabel'],heading))
        if q.get('source',{}).get('userClarification'):story.append(para(q['source']['userClarification']))
        if q.get('answerInstruction'):story.append(para(q['answerInstruction']))
        names=[b['name'] for b in q['prompt'] if b['type']=='source-image']
        if not names:story.append(para(q['problem']))
        for name in names:
            raw=read_file(name)
            with PILImage.open(io.BytesIO(raw)) as loaded:image=loaded.convert('RGB')
            scale=523/image.width;top=0;maximum=max(1,int(610/scale))
            while top<image.height:
                end=min(image.height,top+maximum)
                if end<image.height:
                    sample=image.crop((0,top+maximum//2,image.width,end)).convert('L');pixels=list(sample.getdata());width=sample.width
                    blank=[r for r in range(sample.height) if sum(v<230 for v in pixels[r*width:(r+1)*width])<3]
                    if blank:end=top+maximum//2+blank[-1]+1
                tile=image.crop((0,top,image.width,end));data=io.BytesIO();tile.save(data,format='PNG');data.seek(0);buffers.append(data)
                story.append(Image(data,width=523,height=tile.height*scale));story.append(Spacer(1,6));top=end
        short=[f for f in q['answerFields'] if f['kind']=='short']
        for f in short:
            unit=' ('+f['unit']+')' if f['unit'] else ''
            story.append(para(f['label']+unit+': '+'_ '*20))
        if q.get('requiresExplanation'):
            story.append(para('Giải thích / chứng minh:'))
            for _ in range(3):story.append(para('_ '*42))
        story.append(Spacer(1,6))
        block=story[question_start:];del story[question_start:];story.append(KeepTogether(block))
    def footer(canvas,doc):
        canvas.setFont('5BSchool',8);canvas.drawString(36,22,'5BMath • Bản luyện sắp xếp từ đề nguồn');canvas.drawRightString(559,22,str(doc.page))
    out=io.BytesIO();SimpleDocTemplate(out,pagesize=(595.28,841.89),rightMargin=36,leftMargin=36,topMargin=30,bottomMargin=36,title='5BMath — Đề luyện — '+paper['title'],author='5BMath').build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()
