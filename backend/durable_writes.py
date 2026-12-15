"""Bounded fair scheduling of SQL-only writes, with commit-before-acknowledgement."""
import asyncio,time,logging,os
from collections import deque
from types import SimpleNamespace
from . import platform_api as api,clock_batch

def execute_calls(runtime,functions,budget=.05,observer=None):
    replies=[];began=time.perf_counter()
    with api.connect(getattr(runtime,'capacity_writes',runtime.database_path),True) as db:
        acquired=time.perf_counter()
        proxy=SimpleNamespace(**vars(runtime));proxy.capacity_writes=clock_batch.Lease(db)
        for fn in functions:
            if replies and time.perf_counter()-began>=budget:break
            try:
                with clock_batch.Lease(db).connect(True):value=fn(proxy)
                replies.append((True,value))
            except api.APIError as error:replies.append((False,error))
        executed=time.perf_counter()
    # The context has committed successfully. No result escapes on commit error.
    if observer:
        finished=time.perf_counter()
        for label,elapsed in [('acquire',acquired-began),('sql',executed-acquired),('commit',finished-executed)]:observer(('write/'+label,200,0,elapsed*1000))
    return replies

class DurableWrites:
    def __init__(self,app):
        self.app=app;self.queues={k:deque() for k in ('clock','submit','export','sync','maintenance')}
        self.wake=asyncio.Event();self.task=None;self.stopping=False;self.turn=0
        self.rotation=('clock','submit','clock','export','clock','sync','maintenance');self.coalesced={}
        self.submit_limit=max(1,min(32,int(os.environ.get('MAM_TOAN_SUBMIT_BATCH','32'))))
        self.submit_budget=max(.005,min(.05,float(os.environ.get('MAM_TOAN_SUBMIT_BUDGET_MS','50'))/1000))
        self.submit_gather=max(0,min(.01,float(os.environ.get('MAM_TOAN_SUBMIT_GATHER_MS','2'))/1000))
    def start(self):
        if self.task is None:self.task=asyncio.create_task(self.run())
    async def enqueue(self,lane,payload,key=None):
        self.start()
        if self.stopping:raise api.APIError('Máy chủ đang cập nhật. Hãy thử lại.',503)
        shared=self.coalesced.get(key) if key is not None else None
        if shared is not None:return await asyncio.shield(shared)
        if sum(map(len,self.queues.values()))>=2048:raise api.APIError('Hàng đợi ghi đang bận. Hãy thử lại.',503)
        future=asyncio.get_running_loop().create_future()
        if key is not None:self.coalesced[key]=future
        self.queues[lane].append((future,payload,time.perf_counter(),key));self.wake.set()
        return await asyncio.shield(future)
    async def request(self,scope,body):
        try:return await self.enqueue('clock',(scope,body))
        except api.APIError as e:return e.status,[(b'retry-after',b'1')],b'{"error":"Clock checkpoint was not committed"}'
    async def submit(self,fn,lane='export',key=None):return await self.enqueue(lane,fn,key)
    def choose(self):
        # A clock already waiting100ms takes the next turn, but normal arrivals
        # alternate with exports/sync so neither class can be starved.
        if self.queues['clock'] and time.perf_counter()-self.queues['clock'][0][2]>=.1:return 'clock'
        for _ in self.rotation:
            lane=self.rotation[self.turn%len(self.rotation)];self.turn+=1
            if self.queues[lane]:return lane
        return None
    def finish(self,item,ok,value):
        future,_,_,key=item
        if key is not None and self.coalesced.get(key) is future:self.coalesced.pop(key,None)
        if not future.done():
            if ok:future.set_result(value)
            else:future.set_exception(value)
    async def run(self):
        while True:
            lane=self.choose()
            if lane is None:
                if self.stopping:return
                self.wake.clear();await self.wake.wait();continue
            queue=self.queues[lane];limit=64 if lane=='clock' else self.submit_limit if lane=='submit' else 32
            gathering=time.perf_counter()
            if len(queue)<limit:
                delay=self.submit_gather if lane=='submit'else .002 if lane=='maintenance'else .01
                if delay:await asyncio.sleep(delay)
            gathered=(time.perf_counter()-gathering)*1000
            items=[]
            while queue and len(items)<limit:
                item=queue.popleft()
                if time.perf_counter()-item[2]>(10 if lane=='clock' else 15):self.finish(item,False,api.APIError('Yêu cầu đã chờ quá lâu; chưa xác nhận ghi.',503))
                else:items.append(item)
            if not items:continue
            began=time.perf_counter();metrics=[]
            budget=self.submit_budget if lane=='submit'else .05
            try:
                if getattr(self.app,'sql_workers',None):
                    from .sql_worker import execute,decode_error
                    from .process_pool_recovery import call as process_call
                    results,metrics=await process_call(self.app,'sql_workers',execute,lane,[i[1] for i in items],budget)
                    self.app.metrics.extend(metrics)
                    results=[(ok,value if ok else decode_error(value)) for ok,value in results]
                elif lane=='clock':
                    replies=await asyncio.get_running_loop().run_in_executor(self.app.clock_executor,clock_batch.execute,self.app.runtime,[i[1] for i in items])
                    results=[(True,r) for r in replies]
                else:
                    results=await asyncio.get_running_loop().run_in_executor(self.app.clock_executor,execute_calls,self.app.runtime,[i[1] for i in items],budget,metrics.append)
                    self.app.metrics.extend(metrics)
            except Exception:
                logging.exception('SQL batch result unavailable before acknowledgement; no success sent')
                results=[(False,api.APIError('Chưa thể lưu dữ liệu. Em hãy thử lại.',503)) for _ in items]
            end=time.perf_counter()
            self.app.metrics.append((lane+'/group-'+str(len(results)),200,0,(end-began)*1000))
            for item,(ok,value) in zip(items,results):
                if lane=='submit'and ok:
                    shared={key.split('/')[-1]:elapsed for key,_,_,elapsed in metrics}
                    value={**value,'_timing':{'writer-queue':(began-item[2])*1000,'batch-size':len(results),
                        'batch-gather':gathered,'batch-acquire':shared.get('acquire',0),'batch-sql':shared.get('sql',0),'batch-commit':shared.get('commit',0)}}
                if lane=='clock' and not ok:value=(503,[(b'retry-after',b'1')],b'{"error":"Clock checkpoint was not committed"}');ok=True
                self.app.metrics.append((lane+'/durable',200 if ok else getattr(value,'status',503),(began-item[2])*1000,(end-began)*1000))
                self.finish(item,ok,value)
            for item in reversed(items[len(results):]):queue.appendleft(item)
    async def stop(self):
        self.stopping=True;self.wake.set()
        if self.task:await asyncio.shield(self.task)
