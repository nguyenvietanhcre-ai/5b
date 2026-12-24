"""Bounded native process telemetry: scalar process observations, no business replay."""
import math,os,threading
from dataclasses import dataclass
from functools import wraps
from .sql_metrics import FIELDS,LABELS,NATIVE,CURRENT,route,scope

_sequence=0
_sequence_lock=threading.Lock()
LANES=frozenset(('bootstrap_workers','sql_workers'))
_IPC_FIELDS=tuple(n for n in FIELDS if n not in('rowsRead','rowsWritten','unknownRows','partialCursors'))
# Labels and field names are finite; int counters have at most16 decimal digits,
# duration floats at most32 JSON characters, and every histogram has7 entries.
# The IPC projection therefore fits the export cap without JSON-encoding every
# successful business response merely to rediscover this bound.
assert len(LABELS)*(96+sum(len(n)+24 for n in _IPC_FIELDS)+2*64+7*24)+256<65536

def ipc_snapshot():
    with NATIVE.lock:
        if NATIVE.engine!='native' or len(NATIVE.series)>len(LABELS):raise ValueError('Invalid process metrics')
        rows={}
        for label,counts in NATIVE.series.items():
            if label not in LABELS:raise ValueError('Invalid metric label')
            row={}
            for name in _IPC_FIELDS:
                value=counts.get(name,0)
                if type(value)is not int or not 0<=value<=9007199254740991:raise ValueError('Invalid metric integer')
                row[name]=value
            for name in('elapsedMs','maxMs'):
                value=counts.get(name,0.0)
                if type(value)not in(int,float)or not math.isfinite(value)or value<0:raise ValueError('Invalid metric duration')
                row[name]=float(value)
            buckets=counts.get('latencyBuckets',())
            if len(buckets)!=7 or any(type(v)is not int or not 0<=v<=9007199254740991 for v in buckets):raise ValueError('Invalid histogram')
            row['latencyBuckets']=list(buckets);rows[label]=row
        dropped=NATIVE.dropped
        if type(dropped)is not int or not 0<=dropped<=9007199254740991:raise ValueError('Invalid dropped count')
        return {'engine':'native','series':rows,'dropped':dropped,'truncated':False}

@dataclass(frozen=True)
class WorkerResult:
    # This value travels through the existing private IPC and is never retained
    # by Registry. Business callers receive this exact value after unwrapping.
    value:object
    observation:object=None

def invoke(fn,args):
    # Only fixed labels leave this function. Never retain the request itself.
    label=route(args[0]['path'])if args and type(args[0])is dict and type(args[0].get('path'))is str else 'batch.clock'if args and args[0]=='clock'else'batch.sql'
    with scope(NATIVE,label):
        value=fn(*args) # Preserve original exception path and exactly-once dispatch.
    observation=None
    try:
        global _sequence
        snapshot=ipc_snapshot()
        with _sequence_lock:
            _sequence+=1;sequence=_sequence
        observation={'process':(os.getpid(),NATIVE.started),'sequence':sequence,'snapshot':snapshot}
    except Exception:pass
    return WorkerResult(value,observation)

def operation_scope(fn):
    @wraps(fn)
    def measured(self,*args,**kwargs):
        if os.environ.get('MAM_TOAN_SQL_PROCESS_METRICS_V1')!='1'or not NATIVE.enabled:
            return fn(self,*args,**kwargs)
        payload=self.payload
        label=route(payload[0]['path'])if payload and type(payload[0])is dict and type(payload[0].get('path'))is str else'batch.sql'
        current=CURRENT.get()
        if current and current[0]is NATIVE and current[1]==label:
            return fn(self,*args,**kwargs)
        with scope(NATIVE,label):return fn(self,*args,**kwargs)
    return measured

def snapshot_for(runtime):
    parent=NATIVE.snapshot();registry=getattr(runtime,'sql_metrics_registry',None)
    if registry is None:return parent
    try:return registry.snapshot(parent)
    except Exception:
        parent['processAccounting']='lower-bound';parent['processObservationLoss']=True
        return parent

def _number(value,*,integer=False):
    if isinstance(value,bool)or not isinstance(value,(int,float))or not math.isfinite(value)or value<0:
        raise ValueError('Invalid scalar metric')
    if integer and(type(value)is not int or value>9007199254740991):
        raise ValueError('Invalid integer metric')
    return value

def scalar_snapshot(value):
    """Strict allowlist copy: no caller mapping/row/SQL/payload refs retained."""
    if type(value)is not dict or value.get('engine')!='native':raise ValueError('Invalid metric engine')
    raw=value['series']
    if type(raw)is not dict or len(raw)>len(LABELS):raise ValueError('Invalid metric series')
    series={}
    for label,counts in raw.items():
        if label not in LABELS or type(counts)is not dict:raise ValueError('Invalid metric label')
        row={name:_number(counts.get(name,0),integer=True)for name in FIELDS if name not in('rowsRead','rowsWritten','unknownRows','partialCursors')}
        row.update(elapsedMs=_number(counts.get('elapsedMs',0)),maxMs=_number(counts.get('maxMs',0)))
        buckets=counts.get('latencyBuckets',[])
        if type(buckets)is not list or len(buckets)!=7:raise ValueError('Invalid histogram')
        row['latencyBuckets']=[_number(v,integer=True)for v in buckets]
        series[label]=row
    return {'series':series,'dropped':_number(value.get('dropped',0),integer=True),'truncated':value.get('truncated')is True}

class Registry:
    """Bounded snapshots keyed by lane/generation/process, never dispatch values."""
    def __init__(self,expected,limit=32):
        if set(expected)-LANES or any(type(n)is not int or not 1<=n<=16 for n in expected.values()):
            raise ValueError('Invalid process capacity')
        self.expected=dict(expected);self.limit=max(1,min(32,limit));self.lock=threading.Lock()
        self.generation={lane:0 for lane in expected};self.records={};self.inflight=0;self.loss=0;self.dropped=0

    def begin(self,lane):
        with self.lock:
            if lane not in self.generation:raise ValueError('Unknown process lane')
            self.inflight+=1;return self.generation[lane]

    def finish(self,lane,generation,observation):
        try:
            if type(observation)is not dict:raise ValueError('Missing process observation')
            process=observation['process']
            if type(process)is not tuple or len(process)!=2:raise ValueError('Invalid process epoch')
            pid=_number(process[0],integer=True);started=_number(process[1]);seq=_number(observation['sequence'],integer=True)
            snapshot=scalar_snapshot(observation['snapshot']);key=(lane,generation,pid,started)
            with self.lock:
                previous=self.records.get(key)
                if previous and previous[0]>=seq:return
                if previous:
                    # Cumulative snapshots must never erase already observed
                    # counters, even if telemetry is malformed or reordered.
                    older=previous[1]
                    for label,counts in older['series'].items():
                        newer=snapshot['series'].get(label)
                        if newer is None:
                            snapshot['series'][label]=counts;self.loss+=1;continue
                        for name,value in counts.items():
                            if name=='latencyBuckets':
                                if any(a<b for a,b in zip(newer[name],value)):
                                    self.loss+=1;newer[name]=[max(a,b)for a,b in zip(newer[name],value)]
                            elif newer[name]<value:self.loss+=1;newer[name]=value
                    if snapshot['dropped']<older['dropped']:
                        self.loss+=1;snapshot['dropped']=older['dropped']
                    snapshot['truncated']|=older['truncated']
                if previous is None and len(self.records)>=self.limit:
                    self.dropped+=1;return
                self.records[key]=(seq,snapshot)
        except Exception:
            with self.lock:self.loss+=1
        finally:
            with self.lock:self.inflight=max(0,self.inflight-1)

    def failed(self):
        with self.lock:self.loss+=1;self.inflight=max(0,self.inflight-1)

    def replaced(self,lane):
        with self.lock:
            if lane not in self.generation:raise ValueError('Unknown process lane')
            self.generation[lane]+=1
            # A dead child may have committed before its last snapshot returned.
            self.loss+=1

    def snapshot(self,parent):
        import json
        root=scalar_snapshot(parent)
        with self.lock:
            seen={lane:sum(key[0]==lane and key[1]==gen for key in self.records)for lane,gen in self.generation.items()}
            status={'expected':dict(self.expected),'seenCurrentGeneration':seen,'generations':dict(self.generation),'observedProcessEpochs':len(self.records),'inflight':self.inflight,'observationLoss':self.loss,'droppedProcessObservations':self.dropped}
            snapshots=[value[1]for value in self.records.values()]
        for snap in snapshots:
            root['dropped']+=snap['dropped'];root['truncated']|=snap['truncated']
            for label,counts in snap['series'].items():
                target=root['series'].setdefault(label,{**dict.fromkeys((k for k in counts if k!='latencyBuckets'),0),'latencyBuckets':[0]*7})
                for name,value in counts.items():
                    if name=='latencyBuckets':target[name]=[a+b for a,b in zip(target[name],value)]
                    elif name=='maxMs':target[name]=max(target[name],value)
                    else:target[name]+=value
        # Preserve fixed operator metadata only. Never retain or expose arbitrary
        # parent snapshot keys, which could have been accidentally populated.
        result={key:parent[key]for key in('version','enabled','engine','processStartedAt','volatile','histogramUpperMs','units')if key in parent}
        overflow=False
        for counts in root['series'].values():
            for name,value in counts.items():
                if name=='latencyBuckets':
                    if any(v>9007199254740991 for v in value):overflow=True;counts[name]=[min(v,9007199254740991)for v in value]
                elif type(value)is int and value>9007199254740991:
                    overflow=True;counts[name]=9007199254740991
                elif type(value)is float and not math.isfinite(value):
                    overflow=True;counts[name]=9007199254740991
        result.update(root,scope='coordinator-and-observed-processes',coverage='native-selected-factories+observed-process-pools',snapshotConsistency='eventual-at-dispatch-completion',processCoverage=status,aggregateOverflow=overflow)
        missing=any(seen[lane]<expected for lane,expected in self.expected.items())
        result['processAccounting']='lower-bound'if missing or overflow or status['inflight']or status['observationLoss']or status['droppedProcessObservations']or root['truncated']or root['dropped']else'observed-at-last-completion'
        if len(json.dumps(result,separators=(',',':')).encode())>65536:
            result['series']={};result['truncated']=True;result['processAccounting']='lower-bound';result['dropped']+=1
        return result
