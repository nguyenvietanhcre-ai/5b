"""Native transport for the same sharded directory used in Workers."""
import hashlib
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from .room_directory import RoomDirectoryStore, invite_key, waiting_key
from .room_protocol import RoomError


class NativeDirectory:
    def __init__(self, path, tenant, clock):
        self.path, self.tenant, self.clock = Path(path), tenant, clock
        self.path.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def call(self, method, value):
        if value.get('tenant') != self.tenant:
            raise RoomError('Tenant directory mismatch', 403)
        if method == 'list_shards':
            entries=[]
            more=False
            for bucket in range(16):
                page=self.call('list_rooms',{**value,'bucket':bucket})
                entries.extend(page['rooms']);more=more or page['nextCursor'] is not None
            entries.sort(key=lambda r:(r['createdAt'],r['roomKey']))
            return {'rooms':entries[:26],'more':more or len(entries)>26}
        if method == 'publish_room':
            entry = value['entry']
            RoomDirectoryStore.validate(entry)
            if value.get('index') not in ('invite', 'waiting'):
                raise RoomError('Invalid directory index')
            key = (invite_key(self.tenant, entry['game'], entry['code']) if value['index'] == 'invite'
                   else waiting_key(self.tenant, entry['game'], entry['grade'], entry['pool'], int(entry['roomKey'].split(':')[2][0], 16)))
        elif method == 'lookup_room':
            key = invite_key(self.tenant, value['game'], value['code'])
        elif method == 'list_rooms':
            key = waiting_key(self.tenant, value['game'], value['grade'], value['pool'], value['bucket'])
        else:
            raise RoomError('Unknown directory RPC')
        file = self.path / (hashlib.sha256(key.encode()).hexdigest() + '.sqlite3')
        if file.is_symlink():
            raise RoomError('Invalid directory storage', 503)
        with self.lock, closing(sqlite3.connect(file, timeout=5)) as db:
            def transaction(work):
                with db:
                    return work()
            store = RoomDirectoryStore(db, transaction)
            store.install()
            if method == 'publish_room':
                return store.publish(value['entry'])
            if method == 'lookup_room':
                return {'room': store.lookup(value['code'])}
            return store.waiting(value['game'], value['grade'], value['pool'], self.clock(), value.get('cursor'))
