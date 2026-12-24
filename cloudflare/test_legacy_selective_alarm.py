"""Synthetic method-level cases; run after the active F16 formal ends."""
import ast,asyncio,importlib.util,types,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];PACKAGE=ROOT/'cloudflare/legacy_selective';MODULES=PACKAGE/'modules'
space={};exec(compile((PACKAGE/'reference.py').read_text(),'<old-alarm-reference>','exec'),space)

def method(code):
    node=next(n for n in ast.parse(code).body if isinstance(n,ast.ClassDef)and n.name=='SchoolBackend')
    fn=next(n for n in node.body if isinstance(n,ast.AsyncFunctionDef)and n.name=='schedule_trial_cleanup')
    space={};exec(compile(ast.Module(body=[fn],type_ignores=[]),'<actual-legacy-alarm-method>','exec'),space)
    return space[fn.name]


class Storage:
    def __init__(self,deadline):self.deadline=deadline;self.gets=0;self.sets=[];self.fail_get=False;self.fail_set=False
    async def getAlarm(self):
        self.gets+=1
        if self.fail_get:raise RuntimeError('synthetic read failure')
        return self.deadline
    async def setAlarm(self,value):
        if self.fail_set:raise RuntimeError('synthetic write failure')
        self.sets.append(value);self.deadline=value


class Alarm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old=space['OLD_ALARM_SOURCE']
        cls.old=staticmethod(method(old));cls.new=staticmethod(method((MODULES/'backend_worker.py').read_text()))
    def instance(self,deadline=None,*,warm=False,qa=False):
        return types.SimpleNamespace(trial_alarm_scheduled=warm,env=types.SimpleNamespace(QA_LEGACY_CONTRACT='1'if qa else'0'),ctx=types.SimpleNamespace(storage=Storage(deadline)))
    def call(self,instance,new=True):
        with patch('time.time',return_value=1000):asyncio.run((self.new if new else self.old)(instance))
    def test_old_cold_flag_postpones_an_existing_earlier_alarm(self):
        fake=self.instance(1100000);self.call(fake,new=False)
        self.assertEqual(fake.ctx.storage.deadline,4600000);self.assertEqual(len(fake.ctx.storage.sets),1)
    def test_new_cold_flag_preserves_existing_earlier_deadline(self):
        fake=self.instance(1100000);self.call(fake)
        self.assertEqual(fake.ctx.storage.deadline,1100000);self.assertEqual(fake.ctx.storage.sets,[]);self.assertTrue(fake.trial_alarm_scheduled)
    def test_due_zero_and_future_alarms_are_not_replaced(self):
        for due in (0,999000,1100000,9000000):
            with self.subTest(due=due):
                fake=self.instance(due);self.call(fake);self.assertEqual(fake.ctx.storage.deadline,due);self.assertEqual(fake.ctx.storage.sets,[])
    def test_missing_alarm_is_set_once_and_warm_calls_do_no_storage(self):
        fake=self.instance();self.call(fake);self.call(fake)
        self.assertEqual(fake.ctx.storage.deadline,4600000);self.assertEqual(fake.ctx.storage.gets,1);self.assertEqual(len(fake.ctx.storage.sets),1)
    def test_alarm_callback_null_state_arms_the_next_hour(self):
        # Cloudflare getAlarm is null while the actual handler is running.
        fake=self.instance(None);self.call(fake);self.assertEqual(fake.ctx.storage.deadline,4600000)
    def test_QA_disable_guard_does_not_touch_storage_or_flag(self):
        fake=self.instance(1100000,qa=True);self.call(fake)
        self.assertFalse(fake.trial_alarm_scheduled);self.assertEqual(fake.ctx.storage.gets,0);self.assertEqual(fake.ctx.storage.sets,[])
    def test_storage_read_failure_keeps_flag_retryable(self):
        fake=self.instance();fake.ctx.storage.fail_get=True
        with self.assertRaises(RuntimeError):self.call(fake)
        self.assertFalse(fake.trial_alarm_scheduled);self.assertEqual(fake.ctx.storage.sets,[])
    def test_storage_write_failure_keeps_flag_retryable(self):
        fake=self.instance();fake.ctx.storage.fail_set=True
        with self.assertRaises(RuntimeError):self.call(fake)
        self.assertFalse(fake.trial_alarm_scheduled)


if __name__=='__main__':unittest.main(verbosity=2)
