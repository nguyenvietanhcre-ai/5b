"""ASGI transport for the existing services, with bounded blocking work.

One runtime owns Arena. WebSocket waits use asyncio; HTTP business logic and
SQLite run only on bounded executors. No internal HTTP proxy is involved.
"""
import asyncio,io,json,logging,os,time,secrets,sys,concurrent.futures,multiprocessing,re
from collections import deque
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from . import server as legacy,game_live
from .platform_api import APIError

def metric_route(path):
    for prefix,label in (('/api/v1/practice-sessions/','clock'),('/api/v1/exams/','exam'),('/api/v1/group-games/','group'),('/api/v1/boss/','boss')):
        if path.startswith(prefix):return label+('/answer' if path.endswith(('/answer','/answers')) else '/state')
    if path=='/api/v1/arena':return 'arena'
    return legacy.safe_log_route(path)

class RequestHandler(legacy.Handler):
    def __init__(self,runtime,scope,body=b'',emit=None):
        self.server=runtime;self.command=scope.get('method','GET');self.path=scope.get('raw_path',scope['path'].encode()).decode('ascii','surrogateescape')
        if scope.get('query_string'):self.path+='?'+scope['query_string'].decode('ascii','surrogateescape')
        self.headers=Message()
        for key,value in scope['headers']:self.headers[key.decode('latin1')]=value.decode('latin1')
        if scope.get('type')=='websocket' and scope.get('subprotocols') and not self.headers.get('Sec-WebSocket-Protocol'):
            self.headers['Sec-WebSocket-Protocol']=', '.join(scope['subprotocols'])
        self.rfile=io.BytesIO(body);self.wfile=self;self.client_address=scope.get('client') or ('127.0.0.1',0)
        self.request_version='HTTP/'+scope.get('http_version','1.1');self.requestline=self.command+' '+self.path+' '+self.request_version
        self.api_headers={};self.status=200;self.response_headers=[];self.payload=None;self.emit=emit;self.started=False;self.buffer=io.BytesIO()
    def send_response(self,status,message=None):self.status=status
    def send_header(self,key,value):self.response_headers.append((key.lower().encode('latin1'),str(value).encode('latin1')))
    def end_headers(self):
        self.started=True
        if self.emit:self.emit({'type':'http.response.start','status':self.status,'headers':self.response_headers})
    def write(self,body):
        if self.emit:self.emit({'type':'http.response.body','body':bytes(body),'more_body':True})
        else:self.buffer.write(body)
        return len(body)
    def flush(self):pass
    def log_message(self,*args):pass
    def log_error(self,*args):logging.error('Service error on %s',legacy.safe_log_route(urlsplit(self.path).path))
    def json_response(self,status,payload):self.payload=payload;super().json_response(status,payload)

class SocketBroker:
    def __init__(self,runtime):
        self.runtime=runtime;self.subscribers={};self.owners={};self.task=None;self.app=None
    async def start(self):self.task=asyncio.create_task(self.observe())
    async def stop(self):
        if self.task:self.task.cancel();await asyncio.gather(self.task,return_exceptions=True)
    async def observe(self):
        seen={}
        while True:
            await asyncio.sleep(.1)
            hub=getattr(self.runtime,'game_live_hub',None)
            if not hub:continue
            for key,queues in tuple(self.subscribers.items()):
                version=hub.version(key)
                if key not in seen or seen[key]!=version:
                    seen[key]=version
                    shared=None
                    if key[0]=='boss':
                        from .boss_common import read
                        try:shared=await self.app.blocking(read,self.runtime,key[1],socket=True)
                        except Exception:
                            logging.exception('Room update will retry via authenticated HTTP')
                    for q in tuple(queues):
                        message='{"type":"changed"}'
                        if shared:
                            from .boss_common import packet
                            sid,grade=self.owners[q];message=packet(shared,sid,grade)
                        if q.full():q.get_nowait()
                        q.put_nowait(message)
            for key in tuple(seen):
                if key not in self.subscribers:seen.pop(key,None)
    def add(self,key,q,owner):self.subscribers.setdefault(key,set()).add(q);self.owners[q]=owner
    def remove(self,key,q):
        targets=self.subscribers.get(key,set());targets.discard(q)
        if not targets:self.subscribers.pop(key,None)
        self.owners.pop(q,None)

class Application:
    def __init__(self,runtime):
        self.runtime=runtime
        workers=int(os.environ.get('MAM_TOAN_API_THREADS','2'))
        self.executor=concurrent.futures.ThreadPoolExecutor(max_workers=workers,thread_name_prefix='api')
        self.assets=concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='static-assets')
        self.asset_slots=asyncio.Semaphore(2)
        self.media=concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='media')
        self.fast_reads=concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='game-read');self.fast_slots=asyncio.Semaphore(2)
        self.sockets=concurrent.futures.ThreadPoolExecutor(max_workers=4,thread_name_prefix='socket-auth')
        self.slots=asyncio.Semaphore(workers);self.media_slots=asyncio.Semaphore(2)
        self.metrics=deque(maxlen=50000);self.inflight=0;self.broker=SocketBroker(runtime);self.broker.app=self
        from .clock_batch import ClockBatch
        from .durable_writes import DurableWrites
        self.clock_executor=concurrent.futures.ThreadPoolExecutor(max_workers=1,thread_name_prefix='clock-commit');self.clocks=DurableWrites(self) if getattr(runtime,'capacity_worker_args',None) else ClockBatch(self)
        self.bootstrap_workers=None;self.sql_workers=None;self.wallet_task=None
        self.process_locks={name:asyncio.Lock() for name in ('bootstrap_workers','sql_workers')};self.process_closing=False
        # Keep the process queue short so committed renders and study reads
        # can run while the next bounded cohort prepares its own allocations.
        self.export_slots=asyncio.Semaphore(128)
        # Bound queued submit work before the shared process pool, so ordinary
        # authenticated GETs can still enter the existing read workers.
        self.submit_limit=max(16,min(256,int(os.environ.get('MAM_TOAN_SUBMIT_INFLIGHT','128'))))
        self.submit_reader_limit=max(1,min(16,int(os.environ.get('MAM_TOAN_SUBMIT_READER_JOBS','8'))))
        self.submit_slots=asyncio.Semaphore(self.submit_limit)
        self.submit_reader_slots=asyncio.Semaphore(self.submit_reader_limit)
        self.submit_timing=os.environ.get('MAM_TOAN_SUBMIT_TIMING','0')=='1'
        if getattr(runtime,'capacity_worker_args',None):
            from .process_pool_recovery import create as create_pool
            use_sql_process=os.environ.get('MAM_TOAN_SQL_PROCESS','1')!='0'
            self.read_process_count=int(os.environ.get('MAM_TOAN_BOOTSTRAP_PROCESSES','3'))
            from .sql_metrics import NATIVE
            if NATIVE.enabled and os.environ.get('MAM_TOAN_SQL_PROCESS_METRICS_V1')=='1':
                from .native_process_metrics import Registry
                runtime.sql_metrics_registry=Registry({'bootstrap_workers':self.read_process_count,**({'sql_workers':1}if use_sql_process else{})})
            self.bootstrap_workers=create_pool(self,'bootstrap_workers')
            if use_sql_process:
                self.sql_workers=create_pool(self,'sql_workers')
        runtime.asgi_socket_limit=2048
    async def blocking(self,fn,*args,socket=False,fast=False,asset=False):
        return await asyncio.get_running_loop().run_in_executor(self.sockets if socket else self.assets if asset else self.fast_reads if fast else self.executor,fn,*args)
    async def __call__(self,scope,receive,send):
        if scope['type']=='lifespan':
            while True:
                event=await receive()
                if event['type']=='lifespan.startup':
                    if self.bootstrap_workers:
                        from .capacity_worker import ready
                        from .process_pool_recovery import observed
                        await asyncio.gather(*(observed(self,'bootstrap_workers',self.bootstrap_workers,ready) for _ in range(self.read_process_count)))
                        if self.sql_workers:await observed(self,'sql_workers',self.sql_workers,ready)
                    if self.bootstrap_workers:
                        from .wallet_maintenance import run as maintain_wallets
                        self.wallet_task=asyncio.create_task(maintain_wallets(self))
                    await self.broker.start();await send({'type':'lifespan.startup.complete'})
                elif event['type']=='lifespan.shutdown':
                    if self.wallet_task:
                        self.wallet_task.cancel();await asyncio.gather(self.wallet_task,return_exceptions=True)
                    await self.broker.stop();await self.clocks.stop();await send({'type':'lifespan.shutdown.complete'});return
        if scope['type']=='websocket':return await self.websocket(scope,receive,send)
        if scope['type']!='http':return
        if scope.get('method')=='POST':
            lengths=[value for name,value in scope['headers'] if name.lower()==b'content-length']
            if len(lengths)!=1 or not lengths[0].isdigit() or any(name.lower()==b'transfer-encoding' for name,_ in scope['headers']):
                await send({'type':'http.response.start','status':400,'headers':[(b'connection',b'close'),(b'content-type',b'application/json'),(b'x-content-type-options',b'nosniff')]})
                await send({'type':'http.response.body','body':b'{"error":"Invalid request framing"}'});return
        arrived=time.perf_counter();self.inflight+=1
        original_send=send
        async def measured_send(message):
            if message.get('type')=='http.response.start':message.setdefault('headers',[]).append((b'server-timing',('app;dur=%.2f'%((time.perf_counter()-arrived)*1000)).encode()))
            await original_send(message)
        send=measured_send
        try:
            if self.inflight>4096:
                await send({'type':'http.response.start','status':503,'headers':[(b'retry-after',b'1')]});await send({'type':'http.response.body','body':b'Busy'});return
            body=bytearray()
            while True:
                event=await receive()
                if event['type']=='http.disconnect':return
                body.extend(event.get('body',b''))
                if len(body)>15*1024*1024:
                    await send({'type':'http.response.start','status':413,'headers':[]});await send({'type':'http.response.body','body':b'Request too large'});return
                if not event.get('more_body'):break
            path=scope['path'];large='/stream' in path or '/files/' in path or '/pdf' in path or 'ai-feedback' in path or path.startswith('/api/v1/dictionary-videos')
            from .clock_batch import eligible as batch_eligible
            if batch_eligible(scope):
                if len(body)>(1024 if path.endswith('/heartbeat') else 128*1024 if path.endswith('/answers') else legacy.MAX_BODY):
                    await send({'type':'http.response.start','status':413,'headers':[]});await send({'type':'http.response.body','body':b'Clock payload too large'});return
                status,headers,raw=await self.clocks.request(scope,bytes(body))
                await send({'type':'http.response.start','status':status,'headers':headers+[(b'x-request-id',secrets.token_hex(8).encode())]})
                await send({'type':'http.response.body','body':raw});return
            from .capacity_worker import eligible
            if (self.bootstrap_workers and scope.get('method')=='POST' and path=='/api/v1/practice-exports' and
                    not getattr(self.runtime,'local_pilot',None) and not getattr(self.runtime,'free_vip_pilot',None)):
                if len(body)>legacy.MAX_BODY:
                    await send({'type':'http.response.start','status':413,'headers':[]});await send({'type':'http.response.body','body':b'Request too large'});return
                from .capacity_jobs import export
                packet={key:scope[key] for key in ('method','path','raw_path','query_string','headers','client','http_version') if key in scope}
                status,headers,raw=await export(self,packet,bytes(body))
                await send({'type':'http.response.start','status':status,'headers':headers+[(b'x-request-id',secrets.token_hex(8).encode())]})
                await send({'type':'http.response.body','body':raw})
                self.metrics.append(('export/staged',status,0,(time.perf_counter()-arrived)*1000));return
            if (self.bootstrap_workers and scope.get('method')=='POST' and re.fullmatch(r'/api/v1/exams/\d+/submit',path) and
                    not getattr(self.runtime,'local_pilot',None) and not getattr(self.runtime,'free_vip_pilot',None)):
                if len(body)>legacy.MAX_BODY:
                    await send({'type':'http.response.start','status':413,'headers':[]});await send({'type':'http.response.body','body':b'Request too large'});return
                from .capacity_jobs import submission
                packet={key:scope[key]for key in ('method','path','raw_path','query_string','headers','client','http_version')if key in scope}
                status,headers,raw=await submission(self,packet,bytes(body))
                await send({'type':'http.response.start','status':status,'headers':headers+[(b'x-request-id',secrets.token_hex(8).encode())]})
                await send({'type':'http.response.body','body':raw});return
            if self.bootstrap_workers and scope.get('method')=='GET' and eligible(path,scope.get('query_string',b'')):
                from .capacity_jobs import read
                # Only serializable HTTP context crosses this local process boundary.
                packet={key:scope[key] for key in ('method','path','raw_path','query_string','headers','client','http_version') if key in scope}
                began=time.perf_counter()
                status,headers,raw=await read(self,packet,bytes(body))
                await send({'type':'http.response.start','status':status,'headers':headers+[(b'x-request-id',secrets.token_hex(8).encode())]})
                await send({'type':'http.response.body','body':raw})
                self.metrics.append((legacy.safe_log_route(path),status,0,(time.perf_counter()-began)*1000));return
            if not large:
                handler=RequestHandler(self.runtime,scope,body)
                def dispatch_buffered():
                    try:getattr(handler,'do_'+handler.command,handler.do_other)()
                    except Exception:
                        logging.exception('ASGI service failed on %s',legacy.safe_log_route(path))
                        handler.buffer=io.BytesIO();handler.response_headers=[];handler.json_response(500,{'error':'Chưa thể xử lý yêu cầu.'})
                    return handler.buffer.getvalue()
                fast=scope.get('method')=='GET' and (path=='/api/v1/boss/state' or path.startswith('/api/v1/group-games/rooms/'))
                if scope.get('method')=='POST' and path=='/api/v1/arena' and len(body)<=legacy.MAX_BODY:
                    try:fast=json.loads(body).get('action')=='state'
                    except (ValueError,TypeError,AttributeError,UnicodeError):pass
                asset=scope.get('method') in ('GET','HEAD') and not path.startswith('/api/')
                async with self.asset_slots if asset else self.fast_slots if fast else self.slots:
                    began=time.perf_counter();raw=await self.blocking(dispatch_buffered,fast=fast,asset=asset)
                await send({'type':'http.response.start','status':handler.status,'headers':handler.response_headers+[(b'x-request-id',secrets.token_hex(8).encode())]})
                await send({'type':'http.response.body','body':raw})
                self.metrics.append((metric_route(path),handler.status,(began-arrived)*1000,(time.perf_counter()-began)*1000))
                return
            queue=asyncio.Queue(maxsize=4);loop=asyncio.get_running_loop();cancelled=False
            def emit(message):
                if cancelled:raise BrokenPipeError('Client disconnected')
                asyncio.run_coroutine_threadsafe(queue.put(message),loop).result(timeout=30)
            handler=RequestHandler(self.runtime,scope,body,emit)
            request_id=secrets.token_hex(8)
            def invoke():
                try:
                    action=getattr(handler,'do_'+handler.command,handler.do_other);action()
                    if not handler.started:handler.json_response(500,{'error':'No service response'})
                except (BrokenPipeError,concurrent.futures.TimeoutError):pass
                except Exception:
                    logging.exception('ASGI service failed on %s',legacy.safe_log_route(path))
                    if not handler.started:handler.json_response(500,{'error':'Chưa thể xử lý yêu cầu.'})
                finally:
                    try:emit({'type':'http.response.body','body':b'','more_body':False})
                    except (BrokenPipeError,concurrent.futures.TimeoutError):pass
            async with self.media_slots if large else self.slots:
                began=time.perf_counter();worker=loop.run_in_executor(self.media if large else self.executor,invoke)
                try:
                    while True:
                        message=await queue.get()
                        if message['type']=='http.response.start':message['headers'].append((b'x-request-id',request_id.encode()))
                        await send(message)
                        if message['type']=='http.response.body' and not message.get('more_body'):break
                    await worker
                finally:cancelled=True
            self.metrics.append((legacy.safe_log_route(path),handler.status,(began-arrived)*1000,(time.perf_counter()-began)*1000))
        finally:self.inflight-=1
    async def websocket(self,scope,receive,send):
        first=await receive()
        if first['type']!='websocket.connect':return
        handler=RequestHandler(self.runtime,scope);key=None;q=asyncio.Queue(maxsize=1);hub=None;read_task=change_task=None
        try:
            if await self.blocking(handler.visibility_gate,socket=True):raise APIError('Trang đang tạm ẩn.',403)
            game,rid,owner=await self.blocking(game_live.subscription,handler,True,socket=True);sid,grade=owner
            key=(game,rid);hub=game_live.hub_for(self.runtime);hub.subscribe(key)
            self.broker.add(key,q,owner)
            await send({'type':'websocket.accept','subprotocol':'5bmath-live'})
            if game=='boss':
                from .game_presence import touch
                touch(self.runtime.database_path,rid,sid)
            await send({'type':'websocket.send','text':'{"type":"changed"}'})
            read_task=asyncio.create_task(receive());change_task=asyncio.create_task(q.get())
            interval=45+(sid%100)/100;check_at=time.monotonic()+interval
            while True:
                done,_=await asyncio.wait([read_task,change_task],timeout=max(0,check_at-time.monotonic()),return_when=asyncio.FIRST_COMPLETED)
                if read_task in done:
                    event=read_task.result()
                    if event['type']=='websocket.disconnect':break
                    if event.get('text')in('ping','verify'):
                        await send({'type':'websocket.send','text':'verified'if event.get('text')=='verify'else'pong'});read_task=asyncio.create_task(receive());continue
                    await send({'type':'websocket.close','code':1008,'reason':'Read only channel'});break
                if change_task in done:
                    await send({'type':'websocket.send','text':change_task.result()});change_task=asyncio.create_task(q.get())
                if time.monotonic()>=check_at:
                    if hub.frozen:raise APIError('Updating',503)
                    current=await self.blocking(game_live._capability,handler,game,rid,True,socket=True)
                    if current[0]!=sid:raise APIError('Access changed',403)
                    self.broker.owners[q]=current
                    check_at=time.monotonic()+interval
                    if game=='boss':
                        from .game_presence import touch
                        touch(self.runtime.database_path,rid,sid)
        except APIError as error:
            await send({'type':'websocket.close','code':1013 if error.status==503 else 1008,'reason':'Access changed'})
        except (OSError,RuntimeError):pass
        finally:
            for task in (read_task,change_task):
                if task:task.cancel()
            if key:
                self.broker.remove(key,q)
                if hub:hub.unsubscribe(key)
    def close(self):
        self.process_closing=True
        if self.bootstrap_workers:self.bootstrap_workers.shutdown(wait=True,cancel_futures=True)
        if self.sql_workers:self.sql_workers.shutdown(wait=True,cancel_futures=True)
        for pool in (self.executor,self.assets,self.media,self.sockets,self.clock_executor,self.fast_reads):pool.shutdown(wait=True,cancel_futures=True)

def run(args):
    vendor=str(Path(__file__).parent/'_vendor')
    if vendor not in sys.path:sys.path.insert(0,vendor)
    import uvicorn
    from .game_read_pool import GameReadPool
    runtime=SimpleNamespace(server_port=args.port,server_address=(args.host,args.port),media_reads=GameReadPool(args.database,size=2),review_reads=GameReadPool(args.database,size=2))
    legacy.configure_runtime(runtime,args);runtime.capacity_reads=GameReadPool(args.database,size=int(os.environ.get('MAM_TOAN_READ_POOL','1')));runtime.capacity_writes=runtime.game_writes;runtime.capacity_worker_args=(str(args.database),args.port)
    from .trial_experience import start_cleanup_worker
    from .boss_events import start_cleanup_worker as start_boss
    workers=[start_cleanup_worker(args.database,interval_seconds=60,frozen=legacy.website_cutover_frozen),start_boss(args.database,frozen=legacy.website_cutover_frozen)]
    from .practice_ai import start_worker as start_ai_worker
    workers.append(start_ai_worker(args.database,frozen=legacy.website_cutover_frozen))
    from .mail_delivery import start_worker as start_mail_worker
    workers.append(start_mail_worker(args.database,frozen=legacy.website_cutover_frozen,runtime=runtime))
    from .public_metadata import start_worker as start_metadata_worker
    workers.append(start_metadata_worker(args.database,frozen=legacy.website_cutover_frozen))
    from .student_skill_summary import start_worker as start_journey_worker
    workers.append(start_journey_worker(args.database,frozen=legacy.website_cutover_frozen))
    from .history_index import start_worker as start_history_worker
    workers.append(start_history_worker(args.database,frozen=legacy.website_cutover_frozen))
    app=Application(runtime)
    import signal,faulthandler
    if hasattr(signal,'SIGUSR1'):
        def diagnose(signum,frame):
            groups={}
            for route,status,queue_ms,service_ms in tuple(app.metrics):
                bucket=groups.setdefault(route,{'queue':[],'service':[],'errors':0})
                bucket['queue'].append(queue_ms);bucket['service'].append(service_ms);bucket['errors']+=status>=500
            for row in groups.values():
                for kind in ('queue','service'):
                    values=sorted(row[kind]);row[kind]={'count':len(values),'p95':values[max(0,int(len(values)*.95)-1)],'max':values[-1]}
            logging.warning('CAPACITY_DIAGNOSTICS %s',json.dumps(groups))
            faulthandler.dump_traceback(all_threads=True)
        signal.signal(signal.SIGUSR1,diagnose)
    try:
        uvicorn.run(app,host=args.host,port=args.port,loop='asyncio',http='h11',ws='wsproto',workers=1,access_log=False,log_level='warning',backlog=2048,timeout_keep_alive=10,ws_ping_interval=15,ws_ping_timeout=15)
    finally:
        rooms=getattr(runtime,'room_service',None)
        if rooms:rooms.close()
        for worker,stop in workers:stop.set();worker.join(timeout=2)
        hub=getattr(runtime,'game_live_hub',None)
        if hub:hub.stop.set();hub.worker.join(timeout=2)
        app.close();runtime.media_reads.close();runtime.review_reads.close();runtime.capacity_reads.close();runtime.game_reads.close();runtime.game_writes.close()
