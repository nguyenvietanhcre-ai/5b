"""Exercise production after() scheduling with deterministic interleaved IO."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'cloudflare')]
sdk=types.ModuleType('workers')
sdk.DurableObject=type('FakeDurableObject',(),{})
sdk.WorkerEntrypoint=type('FakeWorkerEntrypoint',(),{})
sdk.Response=SimpleNamespace()
spec=importlib.util.spec_from_file_location('room_schedule_production',ROOT/'cloudflare/room_worker.py')
module=importlib.util.module_from_spec(spec)
with patch.dict(sys.modules,{'workers':sdk}):spec.loader.exec_module(module)

class Store:
    def __init__(self,entry=None):
        self.deadline=5000;self.pending_due=None;self.directory_due=1000 if entry else None
        self.entry=entry;self.loads=0;self.acked=False;self.retried=False
    def delivery_due(self,key):return self.pending_due
    def _load(self,key):
        self.loads+=1
        return 1,{'due':self.deadline,'game':'duel','room':{'status':'playing','public':True,'playMode':'human'}}
    def directory_work(self,key,now):return self.entry,self.directory_due
    def directory_ack(self,entry):self.entry=None;self.directory_due=None
    def directory_retry(self,now):self.retried=True;self.directory_due=3000
    def retain(self,*args):raise AssertionError('An active room must never enter retention')
    def pending(self,key):return [{'eventId':'synthetic-event','signature':'synthetic-signature'}]
    def acknowledge(self,*args,**kwargs):self.acked=True;self.pending_due=None
    def postpone(self,*args):raise AssertionError('Expected a valid authoritative ACK')

class RoomScheduleTests(unittest.IsolatedAsyncioTestCase):
    def owner(self,store,env=None):
        alarms=[]
        async def set_alarm(value):alarms.append(value)
        async def delete_alarm():alarms.append(None)
        async def publish():pass
        return SimpleNamespace(store=store,engine=SimpleNamespace(due=lambda state:state['due']),
            env=env or SimpleNamespace(),ctx=SimpleNamespace(storage=SimpleNamespace(setAlarm=set_alarm,deleteAlarm=delete_alarm)),
            publish=publish,alarms=alarms)
    async def call(self,owner):
        with patch.object(module.time,'time',return_value=1):
            await module.GameRoom.after(owner,'qa:duel:'+'a'*32)
    async def test_active_command_without_remote_io_reuses_current_snapshot(self):
        store=Store();owner=self.owner(store);await self.call(owner)
        self.assertEqual(owner.alarms,[5000]);self.assertEqual(store.loads,1)
    async def test_directory_await_reloads_a_new_earlier_game_deadline(self):
        entry={'game':'duel','code':'ABC12345','grade':5,'pool':'synthetic','status':'playing'}
        store=Store(entry)
        async def publish(raw):
            store.deadline=1500
            return '{"accepted":true}'
        env=SimpleNamespace(TENANT_KEY='qa',ROOM_DIRECTORY=SimpleNamespace(getByName=lambda _:SimpleNamespace(publish_room=publish)))
        owner=self.owner(store,env);await self.call(owner)
        self.assertEqual(owner.alarms,[1500]);self.assertIsNone(store.entry)
    async def test_failed_directory_delivery_keeps_its_retry_deadline(self):
        store=Store({'game':'duel','code':'ABC12345','grade':5,'pool':'synthetic','status':'playing'})
        owner=self.owner(store,SimpleNamespace(TENANT_KEY='qa'));await self.call(owner)
        self.assertTrue(store.retried);self.assertEqual(owner.alarms,[3000])
    async def test_main_ack_removes_the_old_delivery_deadline(self):
        store=Store();store.pending_due=1000
        async def settle(raw):
            store.deadline=2500
            return '{"accepted":true,"eventId":"synthetic-event"}'
        owner=self.owner(store,SimpleNamespace(AUTHORITY=SimpleNamespace(room_settle=settle)))
        await self.call(owner)
        self.assertTrue(store.acked);self.assertEqual(owner.alarms,[2500])

if __name__=='__main__':unittest.main()
