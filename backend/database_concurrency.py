"""Queue writers before opening a SQLite transaction. SQLite remains authoritative."""
from pathlib import Path
from threading import RLock,Lock
_lock=Lock();_writers={}
def writer(path):
    key=str(Path(path).resolve())
    with _lock:return _writers.setdefault(key,RLock())
