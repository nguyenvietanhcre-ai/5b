"""Durable group commit for short practice writes; acknowledge only after commit."""
import asyncio,logging,time,re
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs
from . import platform_api as api

def eligible(scope):
    if scope.get('method')!='POST':return False
    path=scope['path']
    if re.fullmatch(r'/api/v1/practice-sessions/(?:main|school)/(?:\d+|[a-f0-9]{32})/(?:heartbeat|resume|pause)',path):return True
    if re.fullmatch(r'/api/v1/exams/\d+/cursor',path):return True
    return bool(re.fullmatch(r'/api/v1/exams/\d+/answers',path) and parse_qs(scope.get('query_string',b'').decode('utf-8','replace')).get('view')==['mutation'])

class Lease:
    def __init__(self,db):self.db=db
    @contextmanager
    def connect(self,write=False):
        if not write:raise ValueError('Clock batch is a writer')
        self.db.execute('SAVEPOINT clock_request')
        try:
            yield self.db
            self.db.execute('RELEASE clock_request')
        except BaseException:
            self.db.execute('ROLLBACK TO clock_request');self.db.execute('RELEASE clock_request');raise

def execute(runtime,requests):
    from .asgi_server import RequestHandler
    replies=[]
    # Full WAL durability is unchanged. The outer context commits before this
    # function returns, and a failed commit therefore cannot send any success.
    with api.connect(getattr(runtime,'capacity_writes',runtime.database_path),True) as db:
        proxy=SimpleNamespace(**vars(runtime));proxy.capacity_writes=Lease(db)
        for scope,body in requests:
            handler=RequestHandler(proxy,scope,body)
            handler.do_POST()
            replies.append((handler.status,handler.response_headers,handler.buffer.getvalue()))
    return replies

class ClockBatch:
    def __init__(self,app):
        self.app=app;self.queue=asyncio.Queue(maxsize=2048);self.task=None
    def start(self):
        if self.task is None:self.task=asyncio.create_task(self.run())
    async def request(self,scope,body):
        self.start();future=asyncio.get_running_loop().create_future()
        try:self.queue.put_nowait((future,scope,body,time.perf_counter()))
        except asyncio.QueueFull:return 503,[(b'retry-after',b'1')],b'{"error":"Clock queue busy"}'
        return await future
    async def run(self):
        while True:
            items=[await self.queue.get()]
            await asyncio.sleep(.02)
            while len(items)<64:
                try:items.append(self.queue.get_nowait())
                except asyncio.QueueEmpty:break
            active=[]
            for future,scope,body,arrival in items:
                if time.perf_counter()-arrival>10:
                    if not future.done():future.set_result((503,[(b'retry-after',b'1')],b'{"error":"Clock checkpoint expired in queue"}'))
                else:active.append((future,scope,body,arrival))
            if not active:continue
            began=time.perf_counter()
            try:
                replies=await asyncio.get_running_loop().run_in_executor(self.app.clock_executor,execute,self.app.runtime,[(s,b) for _,s,b,_ in active])
            except Exception:
                logging.exception('Clock batch rolled back before acknowledgment')
                replies=[(503,[(b'retry-after',b'1')],b'{"error":"Clock checkpoint was not committed"}')]*len(active)
            finished=time.perf_counter()
            for (future,scope,body,arrival),reply in zip(active,replies):
                label='clock/batch' if scope['path'].endswith('/heartbeat') else 'practice/batch'
                self.app.metrics.append((label,reply[0],(began-arrival)*1000,(finished-began)*1000))
                if not future.done():future.set_result(reply)
    async def stop(self):
        if self.task:self.task.cancel();await asyncio.gather(self.task,return_exceptions=True)
