"""Native compatible Duel API over independently persisted rooms.

Transport/namespace adapters share the account sagas and room engine. This
adapter is not enabled by importing it; configure_runtime enables it only at
the release gate. Legacy rooms return None and retain their existing handler.
"""
import json
import logging
import threading
import time
from . import platform_api as api, room_control
from .room_native import NativeRooms

class NativeRoomService:
    def __init__(self, server, directory, tenant='native-rooms-v1', *, new_duels=False, new_groups=False, new_bots=False, new_boss=False, clock=None, start=False):
        self.server, self.tenant, self.new_duels = server, tenant, new_duels
        self.clock = clock or (lambda: int(time.time() * 1000))
        from .deployment_state import website_cutover_frozen
        self.frozen = website_cutover_frozen
        self.manager = NativeRooms(directory, tenant, settle=self._settle, clock=self.clock, start=start,frozen=self.frozen)
        from .room_requests import RoomRequests
        def run(write, callback):
            with self.connect(write) as db:
                result=callback(db)
            if write:self.wake.set()
            return result
        async def remote(method, value):
            return self.manager.call(method,value,proof=True)
        async def index(method, value):
            return self.manager.index.call(method,value)
        def legacy(handler, method, path, body):
            return getattr(api,'dispatch_legacy',api.dispatch)(handler,method,path,body)
        games = (['duel'] if new_duels else []) + (['capture_flag'] if new_groups else []) + (['duel_bot'] if new_bots else []) + (['boss'] if new_boss else [])
        self.requests = RoomRequests(run,remote,index,legacy,tenant,new_games=games,clock=self.clock)
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        if start:
            self.thread = threading.Thread(target=self._control_loop, name='isolated-room-controls', daemon=True)
            self.thread.start()

    def connect(self, write=False):
        path = getattr(self.server, 'game_writes', self.server.database_path) if write else getattr(self.server, 'game_reads', self.server.database_path)
        return api.connect(path, write)

    def _settle(self, event):
        if self.frozen():raise api.APIError('Đang cập nhật. Em hãy thử lại.',503)
        from .room_settlement import settle
        from .room_receipts import compact_ack
        with self.connect(True) as db:
            return compact_ack(settle(db, event, self.clock()))

    def process_controls(self, limit=8):
        with self.connect() as db:
            items = room_control.read(db, self.clock(), limit)
        applied = 0
        for item in items:
            try:
                result = self.manager.call(item['kind'], json.loads(item['payload_json']), proof=True)
                with self.connect(True) as db:
                    room_control.acknowledge(db, item, result)
                applied += 1
            except Exception:
                with self.connect(True) as db:
                    room_control.postpone(db, item['control_id'], self.clock())
        return applied

    def _control_loop(self):
        while not self.stop.is_set():
            try:
                if self.frozen():
                    self.stop.wait(.5)
                    continue
                self.process_controls()
                with self.connect() as db:
                    next_row = db.execute('SELECT due_at FROM game_room_control_outbox_v1 WHERE acknowledged=0 ORDER BY due_at,control_id LIMIT 1').fetchone()
                delay = max(.05, min(60, (next_row[0] - self.clock()) / 1000)) if next_row else 60
            except Exception:
                logging.getLogger(__name__).warning('Room admission recovery needs retry')
                delay = 5
            self.wake.wait(delay)
            self.wake.clear()

    def dispatch(self, handler, method, path, body):
        import asyncio
        if self.frozen():raise api.APIError('Đang cập nhật. Em hãy thử lại.',503)
        return asyncio.run(self.requests.dispatch(handler,method,path,body))

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=5)
        self.manager.close()
