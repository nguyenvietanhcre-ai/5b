"""Fixed provider endpoints, bounded IO and request-local OAuth replay."""
import io,json,hashlib,os,base64
from pathlib import Path
from urllib.error import HTTPError
from sqlite_storage import REQUEST_SCOPE,NeedsExternal

ALLOWED={('POST','https://api.openai.com/v1/responses'),('POST','https://oauth2.googleapis.com/token'),('GET','https://openidconnect.googleapis.com/v1/userinfo'),('GET','https://api.resend.com/usage'),('POST','https://api.resend.com/emails')}

def configure(env):
    from backend import family_google,mail_delivery
    google=getattr(env,'GOOGLE_OAUTH_CONFIG_JSON','')
    if google and getattr(env,'GOOGLE_CALLBACK_READY','0')=='1':
        target=Path('/tmp/5bmath-google-oauth.json')
        target.write_text(google,encoding='utf8');os.environ['MAM_TOAN_GOOGLE_OAUTH_FILE']=str(target)
    else:os.environ['MAM_TOAN_GOOGLE_OAUTH_FILE']='/tmp/google-not-connected.json'
    key=getattr(env,'MAIL_TOKEN_KEY_BASE64','')
    if key:
        value=base64.b64decode(key,validate=True)
        if len(value)!=32:raise ValueError('Invalid mail signing key')
        target=Path('/tmp/5bmath-mail-token.key');target.write_bytes(value)
        os.environ['MAM_TOAN_MAIL_TOKEN_KEY_FILE']=str(target)
    resend=getattr(env,'MAM_TOAN_RESEND_API_KEY','')
    os.environ['MAM_TOAN_RESEND_API_KEY']=resend
    os.environ['MAM_TOAN_MAIL_PROVIDER']='resend' if resend else 'disabled'
    family_google.urlopen=urlopen

def google_lifecycle(event,identity):
    scope=REQUEST_SCOPE.get()
    if scope is None:raise RuntimeError('Missing OAuth request scope')
    key=('google-claimed',identity)
    if event=='claimed':scope.crypto[key]=True
    if event=='claimed_here':return bool(scope.crypto.get(key))

def provider(req,timeout=15):
    method,url=req.get_method(),req.full_url
    if (method,url)not in ALLOWED:raise ValueError('Provider endpoint not allowed')
    from js import fetch,Request,Object,AbortSignal
    from pyodide.ffi import run_sync,to_js
    options={'method':method,'headers':dict(req.header_items()),'redirect':'manual','signal':AbortSignal.timeout(int(timeout*1000))}
    if req.data is not None:options['body']=req.data.decode('utf8')
    response=run_sync(fetch(Request.new(url,to_js(options,dict_converter=Object.fromEntries))))
    data=bytearray();reader=response.body.getReader()
    while True:
        part=run_sync(reader.read())
        if part.done:break
        data.extend(part.value.to_bytes())
        if len(data)>262144:
            run_sync(reader.cancel());raise ValueError('Provider response exceeds bound')
    return int(response.status),bytes(data)

def urlopen(req,timeout=15):
    scope=REQUEST_SCOPE.get()
    if scope is None:raise RuntimeError('Provider IO requires request scope')
    key=('auth-provider',hashlib.sha256((req.get_method()+req.full_url+json.dumps(sorted(req.header_items()))).encode()+(req.data or b'')).hexdigest())
    if key not in scope.crypto:
        def perform():
            try:return True,provider(req)
            except Exception:return False,None
        raise NeedsExternal(key,perform)
    ok,result=scope.crypto[key]
    if not ok:raise RuntimeError('Provider unavailable')
    status,data=result
    if not 200<=status<300:raise HTTPError(req.full_url,status,'Provider rejected request',{},io.BytesIO(data))
    return io.BytesIO(data)

class MailTransport:
    """Mail runner calls this outside all SQL transactions; never replay a send."""
    def request(self,method,route,data=None,event=None):
        from urllib.request import Request
        from backend.mail_delivery import Rejected,read_secret,packed
        headers={'Authorization':'Bearer '+read_secret('MAM_TOAN_RESEND_API_KEY'),'Content-Type':'application/json'}
        if event:headers['Idempotency-Key']=event
        status,raw=provider(Request('https://api.resend.com'+route,method=method,headers=headers,data=None if data is None else packed(data).encode()))
        if status>=500:raise RuntimeError('provider_result_unknown')
        if not 200<=status<300:
            try:name=json.loads(raw).get('name','')
            except Exception:name=''
            raise Rejected(name if name in ('daily_quota_exceeded','monthly_quota_exceeded','rate_limit_exceeded')else 'provider_rejected_'+str(status))
        return json.loads(raw)
    def usage(self,at):
        from backend.mail_delivery import Resend
        return Resend.usage(self,at)
    def send(self,payload,event):
        from backend.mail_delivery import Resend
        return Resend.send(self,payload,event)

def mail_tick(database):
    """Reset-only outbox. Durable claim commits before the single provider send."""
    from backend import mail_delivery as m,platform_api as api
    from datetime import timedelta
    import secrets
    at=m.instant();claim=secrets.token_hex(16)
    def stage():
        with api.connect(database,True)as db:
            settings=db.execute('SELECT * FROM mail_settings WHERE id=1').fetchone()
            if settings['sender_until']and settings['sender_until']>m.stamp(at):return False
            # Avoid network and writes when there is no eligible reset job.
            if not db.execute("SELECT 1 FROM mail_outbox WHERE kind='reset' AND state='queued' AND next_at<=? AND expires_at>? LIMIT 1",(m.stamp(at),m.stamp(at))).fetchone():return False
            db.execute("UPDATE mail_outbox SET state='unknown',error='interrupted_send' WHERE state='sending'")
            db.execute('UPDATE mail_settings SET sender_claim=?,sender_until=?,last_tick=? WHERE id=1',(claim,m.stamp(at+timedelta(minutes=2)),m.stamp(at)))
            return True
    if not m.configuration()['available']or not database.run(stage):return False
    transport=MailTransport()
    try:
        try:usage=transport.usage(at)
        except Exception:return False
        def reserve():
            with api.connect(database,True)as db:
                old=json.loads(db.execute('SELECT quota_json FROM mail_settings WHERE id=1').fetchone()[0]or'{}')
                for k in ('daily','monthly'):
                    if old.get(k,{}).get('resets_at')==usage[k]['resets_at']:usage[k]['used']=max(usage[k]['used'],old[k]['used'])
                if m.remaining(db,usage,at)<=0:return None
                row=db.execute("SELECT * FROM mail_outbox WHERE kind='reset' AND state='queued' AND next_at<=? AND expires_at>? ORDER BY created_at,id LIMIT 1",(m.stamp(at),m.stamp(at))).fetchone()
                if not row:return None
                job=dict(row)
                if db.execute('SELECT 1 FROM mail_suppressions WHERE email=?',(job['recipient'],)).fetchone():
                    db.execute("UPDATE mail_outbox SET state='cancelled',error='recipient_suppressed' WHERE id=?",(job['id'],));return None
                db.execute("UPDATE mail_outbox SET state='sending',attempted_at=?,attempts=attempts+1,provider='resend' WHERE id=?",(m.stamp(at),job['id']))
                attempt=db.execute('INSERT INTO mail_attempts(outbox_id,started_at)VALUES(?,?)',(job['id'],m.stamp(at))).lastrowid
                for k in ('daily','monthly'):usage[k]['used']+=1
                db.execute('UPDATE mail_settings SET quota_json=?,quota_at=?,last_error=NULL WHERE id=1',(m.packed(usage),m.stamp(at)))
                return job,attempt
        reserved=database.run(reserve)
        if not reserved:return False
        job,attempt=reserved;identity=None;error=None;counted=1;retry=m.stamp(at)
        try:
            content=database.run(lambda:m.payload(database,job,at));identity=transport.send(content,job['event_key']);state='accepted'
        except m.Rejected as e:
            state='failed';error=e.code;counted=0
            if e.code in ('daily_quota_exceeded','monthly_quota_exceeded'):
                state='queued';retry=usage['daily'if e.code.startswith('daily')else'monthly']['resets_at']
            elif e.code=='rate_limit_exceeded':state='queued';retry=m.stamp(at+timedelta(seconds=30))
        except Exception:state='unknown';error='send_result_unknown'
        def finish():
            with api.connect(database,True)as db:
                if not counted:
                    for k in ('daily','monthly'):usage[k]['used']=max(0,usage[k]['used']-1)
                    db.execute('UPDATE mail_settings SET quota_json=? WHERE id=1',(m.packed(usage),))
                db.execute("UPDATE mail_outbox SET state=?,provider_id=?,error=?,next_at=? WHERE id=? AND state='sending'",(state,identity,error,retry,job['id']))
                db.execute('UPDATE mail_attempts SET counted=?,outcome=? WHERE id=?',(counted,state,attempt))
                if identity:
                    from backend.mail_webhook import reconcile
                    reconcile(db,identity)
        database.run(finish);return True
    finally:
        def release():
            with api.connect(database,True)as db:db.execute('UPDATE mail_settings SET sender_claim=NULL,sender_until=NULL WHERE id=1 AND sender_claim=?',(claim,))
        database.run(release)

def openai_urlopen(req,timeout=45):
    # Called only after the job and call reservation have committed.
    status,data=provider(req,timeout=timeout)
    if not 200<=status<300:raise HTTPError(req.full_url,status,'Provider rejected request',{},io.BytesIO(data))
    return io.BytesIO(data)
