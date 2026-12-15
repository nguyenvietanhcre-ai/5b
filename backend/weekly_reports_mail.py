"""One deterministic email renderer; Cloudflare transport is opt-in and never used by the pilot UI."""
import html
import json
import os
import re
import urllib.request
from email.message import EmailMessage
from email.policy import SMTP
from datetime import timedelta
from .weekly_reports import week_start,ACTIVITIES

FROM='hotro@5bmath.vn'

def build_email(week,children,identity):
    start=week_start(week);end=start+timedelta(days=6)
    subject=f'5BMath · Tuần học {start:%d/%m}–{end:%d/%m/%Y}'
    text=[subject,'DỮ LIỆU MẪU · Email xem trước, chưa gửi đến phụ huynh.','']
    sections=[]
    esc=lambda value:html.escape(str(value),quote=True)
    headings=(('learned','Con đã học'),('progress','Điểm tiến bộ'),('review','Nội dung cần ôn'))
    for child in children:
        metrics=child['snapshot']['metrics']
        stats=(f"{metrics['completedVideos']} video đã đánh dấu hoàn thành · {metrics['submittedExercises']} bài luyện đã nộp")
        if metrics['firstTotal']:
            stats+=f" · Lần đầu: {metrics['firstCorrect']}/{metrics['firstTotal']} câu đúng"
        if metrics['repeatTotal']:
            stats+=f" · Ôn lại: {metrics['repeatCorrect']}/{metrics['repeatTotal']} câu đúng"
        text.extend([child['child_name']+' · Lớp '+str(child['grade']),stats])
        content='<p style="color:#526b60;font-size:14px;line-height:1.6">'+esc(stats)+'</p>'
        if child['state']=='no_activity':
            notice='Tuần này chưa có hoạt động học tập được ghi nhận. Chưa đủ dữ liệu để tạo nhận xét AI.'
            content+='<p>'+notice+'</p>';text.append(notice)
        else:
            for key,title in headings:
                content+='<h3 style="font-size:16px;color:#1F6248;margin:20px 0 8px">'+title+'</h3><ul style="padding-left:20px">'
                text.append(title+':')
                for item in child['result'][key]:
                    content+='<li style="margin:8px 0;line-height:1.7">'+esc(item['text'])+'</li>';text.append('- '+item['text'])
                content+='</ul>'
            content+='<h3 style="font-size:16px;color:#1F6248">Cùng con tuần tới</h3><ol style="padding-left:20px">'
            text.append('Cùng con tuần tới:')
            for item in child['result']['nextSteps']:
                activity=ACTIVITIES[item['activityId']];url='https://5bmath.vn'+activity['href']
                content+='<li style="margin:8px 0;line-height:1.7">'+esc(item['text'])+' <a style="color:#1F6248" href="'+esc(url)+'">'+esc(activity['title'])+'</a></li>'
                text.append('- '+item['text']+' '+url)
            content+='</ol>'
        text.append('')
        sections.append('<section style="background:white;border:1px solid #dce6dc;border-radius:18px;padding:24px;margin:20px 0"><h2 style="margin:0;color:#203A32;font-size:21px">'+esc(child['child_name'])+' <span style="font-size:14px;font-weight:400">· Lớp '+str(child['grade'])+'</span></h2>'+content+'</section>')
    text.extend(['Nhận xét AI dựa trên dữ liệu được ghi nhận, phụ huynh có thể trao đổi thêm qua '+FROM+'.',
                 'Xem báo cáo trong Góc Phụ Huynh: https://5bmath.vn/gia-dinh/'])
    body='''<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;background:#FFF9ED;color:#203A32;font-family:Arial,sans-serif"><main style="max-width:640px;margin:auto;padding:24px 16px">
<header style="background:#1F6248;color:white;padding:26px;border-radius:20px"><p style="letter-spacing:2px;font-size:13px;margin:0">5BMath · Gieo Mầm Toán</p><h1 style="font-size:26px;line-height:1.3">Một tuần cùng con lớn lên</h1><p>WEEK</p></header>
<p style="background:#FFBE73;border-radius:10px;padding:12px;font-size:14px">DỮ LIỆU MẪU · Email xem trước, chưa gửi đến phụ huynh.</p>
CHILDREN
<a href="https://5bmath.vn/gia-dinh/" style="display:inline-block;background:#1F6248;color:white;text-decoration:none;padding:14px 22px;border-radius:12px">Mở Góc Phụ Huynh</a>
<p style="font-size:13px;color:#526b60;line-height:1.7">Nhận xét AI dựa trên dữ liệu được ghi nhận. Phụ huynh có thể trả lời email để trao đổi thêm với 5BMath.<br>Tuỳ chọn nhận email tuần sẽ có trong Góc Phụ Huynh khi phát hành chính thức.</p>
</main></body></html>'''.replace('WEEK',esc(f'{start:%d/%m}–{end:%d/%m/%Y}')).replace('CHILDREN',''.join(sections))
    plain='\n'.join(text)
    message=EmailMessage(policy=SMTP);message['From']='5BMath <'+FROM+'>';message['Reply-To']=FROM
    message['To']='preview@example.invalid';message['Subject']=subject;message['Message-ID']='<weekly-'+identity+'@5bmath.vn>'
    message.set_content(plain);message.add_alternative(body,subtype='html')
    return {'subject':subject,'html':body,'text':plain,'eml':message.as_string(),'childCount':len(children),'from':FROM,'to':'preview@example.invalid'}

def cloudflare_payload(email,recipient):
    if not isinstance(recipient,str) or len(recipient)>254 or not re.fullmatch(r'[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+',recipient):raise ValueError('Invalid recipient')
    return {'from':FROM,'to':recipient,'reply_to':FROM,'subject':email['subject'],'html':email['html'],'text':email['text']}

def send_cloudflare(email,recipient,opener=None):
    # Separate explicit activation is required. The pilot exposes capture(), never this method.
    if os.environ.get('WEEKLY_CLOUDFLARE_SEND_ENABLED')!='1':raise RuntimeError('Cloudflare delivery is disabled')
    account=os.environ.get('CLOUDFLARE_ACCOUNT_ID','')
    if not re.fullmatch(r'[a-f0-9]{32}',account):raise RuntimeError('Missing Cloudflare account')
    secret_file=os.environ.get('CLOUDFLARE_EMAIL_TOKEN_FILE')
    if not secret_file:raise RuntimeError('Missing email-sending token file')
    from pathlib import Path
    secret=Path(secret_file).read_text().strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{20,256}',secret):raise RuntimeError('Invalid email token')
    payload=cloudflare_payload(email,recipient)
    request=urllib.request.Request('https://api.cloudflare.com/client/v4/accounts/'+account+'/email/sending/send',
       data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+secret,'Content-Type':'application/json'},method='POST')
    from .ai_provider import NoRedirect
    try:
        with (opener or urllib.request.build_opener(NoRedirect)).open(request,timeout=25) as response:
            raw=response.read(64001)
            if len(raw)>64000:raise ValueError('response size')
            result=json.loads(raw)
            if result.get('success') is not True:raise ValueError('provider refused')
            # Accepted is not a promise of final inbox delivery. Persist provider outcome for reconciliation.
            return {'state':'accepted','result':result.get('result',{})}
    except Exception:
        raise RuntimeError('Cloudflare delivery outcome unknown; reconcile before resending') from None
