"""Explicit process-safe read stages; never expose an internal sync signal as HTTP."""
import json,time
from . import platform_api as api

class SynchronizationRequired(Exception):
    def __init__(self,bootstrap,owner,study=False):self.bootstrap=bootstrap;self.owner=owner;self.study=study;super().__init__('Authoritative reconciliation required')

def packet(handler,payload,status=200):
    handler.json_response(status,payload)
    return handler.status,handler.response_headers,handler.buffer.getvalue()

def error_packet(handler,error):
    body={'error':str(error)}
    for name in ('familyAccessChanged','code','allocation','gameClaim','gameConflicts'):
        if hasattr(error,name):body[name]=getattr(error,name)
    return packet(handler,body,getattr(error,'status',400))


def worker_submit(scope,raw,action,owner=None,exam_id=None):
    from .capacity_worker import _runtime
    from .asgi_server import RequestHandler
    from . import practice_submission
    handler=RequestHandler(_runtime,scope,raw)
    wall,cpu=time.perf_counter(),time.process_time()
    def measured(result):
        # IPC-only metadata: never included in the student's JSON. A worker
        # runs one job at a time, so its process CPU belongs to this job.
        result['_worker_timing']={'wall':(time.perf_counter()-wall)*1000,'cpu':(time.process_time()-cpu)*1000}
        return result
    try:
        if action=='prepare':
            if handler.headers.get('Content-Type','').split(';')[0].strip()!='application/json':raise api.APIError('Use application/json',415)
            body=json.loads(raw.decode('utf-8'))
            if not isinstance(body,dict):raise api.APIError('Dữ liệu gửi lên không hợp lệ.')
            own=practice_submission.prepare(handler,exam_id,body)
            return measured({'prepared':(own,body)})
        if action!='render':raise ValueError('Unsupported submission stage')
        payload,status=practice_submission.render(handler,owner,exam_id)
        return measured({'response':packet(handler,payload,status)})
    except api.APIError as error:return measured({'response':error_packet(handler,error)})
    except (ValueError,TypeError,UnicodeError,RecursionError):
        return measured({'response':packet(handler,{'error':'Dữ liệu gửi lên không hợp lệ.'},400)})


async def submission(app,scope,raw):
    """Keep full results; ACK is downstream of durable commit."""
    from .asgi_server import RequestHandler
    from .sql_worker import Operation
    from .process_pool_recovery import call as process_call
    start=time.perf_counter();timing={}
    try:
        async with app.submit_slots:
            timing['submit-admit']=(time.perf_counter()-start)*1000
            began=time.perf_counter()
            async with app.submit_reader_slots:
                result=await process_call(app,'bootstrap_workers',worker_submit,scope,raw,'prepare',None,int(scope['path'].split('/')[4]))
            timing['submit-prepare']=(time.perf_counter()-began)*1000
            _worker_timing(timing,'prepare',result)
            if 'response'in result:return _submission_packet(result['response'],timing if getattr(app,'submit_timing',False)else{})
            owner,body=result['prepared'];eid=int(scope['path'].split('/')[4])
            began=time.perf_counter()
            token=await app.clocks.submit(Operation('submit',(scope,raw,eid,owner,body)),'submit')
            timing['submit-write']=(time.perf_counter()-began)*1000
            timing.update(token.get('_timing',{}))
            began=time.perf_counter()
            async with app.submit_reader_slots:
                result=await process_call(app,'bootstrap_workers',worker_submit,scope,raw,'render',owner,eid)
            timing['submit-render']=(time.perf_counter()-began)*1000
            _worker_timing(timing,'render',result)
            app.metrics.append(('submit/full-response',result['response'][0],0,(time.perf_counter()-start)*1000))
            return _submission_packet(result['response'],timing if getattr(app,'submit_timing',False)else{})
    except api.APIError as error:
        return _submission_packet(error_packet(RequestHandler(app.runtime,scope,raw),error),timing if getattr(app,'submit_timing',False)else{})


def _worker_timing(timing,stage,result):
    worker=result.get('_worker_timing')
    if worker is None:return
    timing['submit-'+stage+'-worker']=worker['wall']
    timing['submit-'+stage+'-cpu']=worker['cpu']
    # This remainder includes admission to the reader gate, executor queue,
    # IPC/pickle and scheduling. It is not claimed to be pure queue time.
    timing['submit-'+stage+'-dispatch']=max(0,timing['submit-'+stage]-worker['wall'])


def _submission_packet(response,timing):
    status,headers,raw=response
    values=[]
    for key,value in timing.items():
        if key=='batch-size':values.append(key+';desc="'+str(int(value))+'"')
        else:values.append(key+';dur='+format(max(0,float(value)),'.3f'))
    return status,headers+([(b'server-timing',','.join(values).encode('ascii'))]if values else []),raw

def worker_export(scope,raw,action,owner=None,eid=None):
    from .capacity_worker import _runtime
    from .asgi_server import RequestHandler
    from . import staged_exports,server
    h=RequestHandler(_runtime,scope,raw)
    try:
        if server.website_cutover_frozen():raise api.APIError('Website đang cập nhật. Hãy thử lại.',503)
        if action=='prepare':
            if h.headers.get('Content-Type','').split(';')[0].strip()!='application/json':raise api.APIError('Use application/json',415)
            body=json.loads(raw.decode('utf-8'))
            if not isinstance(body,dict):raise api.APIError('Dữ liệu gửi lên không hợp lệ.')
            own,selection=staged_exports.prepare(h,body)
            return {'prepared':(own,selection,body)}
        if action!='render':raise ValueError('Unsupported read stage')
        payload,status=staged_exports.render(h,owner,eid)
        return {'response':packet(h,payload,status)}
    except api.APIError as error:return {'response':error_packet(h,error)}
    except (ValueError,TypeError,UnicodeError,RecursionError):return {'response':packet(h,{'error':'Dữ liệu gửi lên không hợp lệ.'},400)}

async def export(app,scope,raw):
    from .asgi_server import RequestHandler
    try:
        async with app.export_slots:return await _export(app,scope,raw)
    except api.APIError as error:return error_packet(RequestHandler(app.runtime,scope,raw),error)

async def _export(app,scope,raw):
    import asyncio
    from . import staged_exports
    from .sql_worker import Operation
    from .process_pool_recovery import call as process_call
    from .asgi_server import RequestHandler
    h=RequestHandler(app.runtime,scope,raw)
    for attempt in range(3):
        result=await process_call(app,'bootstrap_workers',worker_export,scope,raw,'prepare')
        if 'response' in result:return result['response']
        owner,selection,body=result['prepared']
        commit=Operation('export',(scope,raw,body,owner,selection))
        try:eid=await app.clocks.submit(commit,'export')
        except staged_exports.PreparationChanged:
            app.metrics.append(('export/reprepare',409,0,0));continue
        except api.APIError as error:return error_packet(h,error)
        result=await process_call(app,'bootstrap_workers',worker_export,scope,raw,'render',owner,eid)
        return result['response']
    return error_packet(h,api.APIError('Kho hoặc lịch sử vừa thay đổi. Hãy thử lại; chưa trừ lượt.',409))

async def read(app,scope,raw):
    from .asgi_server import RequestHandler
    try:return await _read(app,scope,raw)
    except api.APIError as error:return error_packet(RequestHandler(app.runtime,scope,raw),error)

async def _read(app,scope,raw):
    import asyncio
    from .capacity_worker import dispatch
    from .practice_bootstrap import synchronize
    from .sql_worker import Operation
    from .process_pool_recovery import call as process_call
    from .asgi_server import RequestHandler
    for attempt in range(3):
        result=await process_call(app,'bootstrap_workers',dispatch,scope,raw)
        if not isinstance(result,dict):return result
        if result.get('coordinator'):
            # Only a due exam GET reaches this branch. Reauthenticate and grade
            # in the owner; stateless readers never acquire the expiry writer.
            handler=RequestHandler(app.runtime,scope,raw)
            async with app.slots:
                await app.blocking(handler.do_GET)
            return handler.status,handler.response_headers,handler.buffer.getvalue()
        bootstrap,owner,study=result['synchronize']
        sync=Operation('sync',(scope,raw,bootstrap,owner,study))
        try:await app.clocks.submit(sync,'sync',key=('sync',bootstrap,tuple(owner) if owner else None,study))
        except api.APIError as error:return error_packet(RequestHandler(app.runtime,scope,raw),error)
        # Each caller independently reauthenticates and reads live balances.
    return error_packet(RequestHandler(app.runtime,scope,raw),api.APIError('Quyền học vừa cập nhật. Em hãy thử lại.',409))
