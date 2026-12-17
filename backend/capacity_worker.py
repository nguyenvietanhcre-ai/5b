"""Stateless bootstrap workers only. Arena/game actions never run here."""
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit,parse_qs
import os,io,re
_runtime=None

def eligible(path,query=b''):return bool(re.fullmatch(r'/api/v1/exams/\d+',urlsplit(path).path)) or urlsplit(path).path in ('/api/v1/page-bootstrap','/api/v1/practice-bootstrap','/api/v1/practice-catalogue','/api/v1/dictionary-videos','/api/family/cart/catalog') or path=='/api/v1/session' and parse_qs(query.decode()).get('view')==['study']

class NoGameRuntime:
    def __getattr__(self,name):raise RuntimeError('Game state belongs to the coordinator, not a bootstrap worker')

def initialize(database,port):
    global _runtime
    from .server import configure_runtime
    from .game_read_pool import GameReadPool
    runtime=SimpleNamespace(server_port=port,server_address=('0.0.0.0',port))
    configure_runtime(runtime,SimpleNamespace(database=Path(database),port=port))
    runtime.arena=NoGameRuntime();runtime.capacity_reads=GameReadPool(Path(database),size=1);runtime.capacity_writes=runtime.game_writes;runtime.defer_wallet_sync=True
    _runtime=runtime

def ready():return os.getpid()

def dispatch(scope,body):
    if scope.get('method')!='GET' or not eligible(scope['path'],scope.get('query_string',b'')):raise ValueError('This route requires the coordinator')
    from .asgi_server import RequestHandler
    from .capacity_jobs import SynchronizationRequired
    from .practice_exam_read import CoordinatorRequired
    handler=RequestHandler(_runtime,scope,body)
    try:handler.do_GET()
    except SynchronizationRequired as required:return {'synchronize':(required.bootstrap,required.owner,required.study)}
    except CoordinatorRequired:return {'coordinator':True}
    return handler.status,handler.response_headers,handler.buffer.getvalue()
