"""One SQL-only process. Arena, checkout and live game state stay in the owner."""
from dataclasses import dataclass
from . import platform_api as api
from .native_process_metrics import operation_scope

@dataclass(frozen=True)
class Operation:
    action:str
    payload:tuple
    @operation_scope
    def __call__(self,runtime):
        from .asgi_server import RequestHandler
        if self.action=='export':
            from .staged_exports import commit
            scope,raw,body,owner,selection=self.payload
            return commit(RequestHandler(runtime,scope,raw),body,owner,selection)
        if self.action=='sync':
            from .practice_bootstrap import synchronize
            scope,raw,bootstrap,owner,study=self.payload
            return synchronize(RequestHandler(runtime,scope,raw),bootstrap,owner,[],True,study)
        if self.action=='submit':
            from .practice_submission import commit
            scope,raw,exam_id,owner,body=self.payload
            return commit(RequestHandler(runtime,scope,raw),exam_id,owner,body)
        if self.action=='maintenance':
            from .wallet_maintenance import sync_due
            return sync_due(runtime,self.payload)
        raise ValueError('Unsupported SQL operation')

def initialize(database,port):
    from . import capacity_worker
    capacity_worker.initialize(database,port)
    capacity_worker._runtime.defer_wallet_sync=False

def encode_error(error):
    from .staged_exports import PreparationChanged
    return {'status':error.status,'message':str(error),'preparationChanged':isinstance(error,PreparationChanged),'attributes':{k:getattr(error,k) for k in ('familyAccessChanged','code','allocation','gameClaim','gameConflicts') if hasattr(error,k)}}

def decode_error(value):
    from .staged_exports import PreparationChanged
    error=PreparationChanged() if value['preparationChanged'] else api.APIError(value['message'],value['status'])
    for k,v in value['attributes'].items():setattr(error,k,v)
    return error

def execute(lane,payloads,budget):
    from .capacity_worker import _runtime
    from . import durable_writes,clock_batch
    metrics=[]
    if lane=='clock':results=[(True,r) for r in clock_batch.execute(_runtime,payloads)]
    else:
        if not all(isinstance(p,Operation) for p in payloads):raise ValueError('Only explicit SQL operations may run in writer process')
        results=durable_writes.execute_calls(_runtime,payloads,budget,metrics.append)
    # Encode exceptional results so custom no-arg exception constructors are
    # never unpickled as a remote exception. Commit has finished before return.
    return [(ok,value if ok else encode_error(value)) for ok,value in results],metrics
