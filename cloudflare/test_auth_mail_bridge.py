import unittest,tempfile,os,json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import Request
from urllib.error import HTTPError
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase,REQUEST_SCOPE,RequestScope,NeedsExternal
import auth_mail_bridge as bridge

class AuthMailBridgeTests(unittest.TestCase):
 def test_provider_results_only_replay_in_current_request(self):
  db=StorageDatabase(FakeStorage());calls=[]
  def upstream(req):calls.append(req.full_url);return 200,b'{"sub":"synthetic"}'
  with patch.object(bridge,'provider',side_effect=upstream):
   def operation():
    with db.connect(True)as connection:
     connection.execute('CREATE TABLE IF NOT EXISTS proof(value TEXT)')
     raw=bridge.urlopen(Request('https://openidconnect.googleapis.com/v1/userinfo')).read()
     connection.execute('INSERT INTO proof VALUES(?)',(raw.decode(),))
     return raw
   self.assertEqual(db.run(operation),b'{"sub":"synthetic"}')
   self.assertEqual(db.storage.db.execute('SELECT count(*)FROM proof').fetchone()[0],1)
   db.run(operation);self.assertEqual(len(calls),2)
  self.assertIsNone(REQUEST_SCOPE.get())
 def test_http_error_is_not_success_and_redirect_endpoint_is_rejected(self):
  token=REQUEST_SCOPE.set(RequestScope())
  try:
   req=Request('https://oauth2.googleapis.com/token',data=b'x=1')
   with patch.object(bridge,'provider',return_value=(302,b'')):
    try:bridge.urlopen(req)
    except NeedsExternal as external:REQUEST_SCOPE.get().crypto[external.key]=external.perform()
    with self.assertRaises(HTTPError):bridge.urlopen(req)
   with self.assertRaises(ValueError):bridge.provider(Request('https://example.test/collect'))
  finally:REQUEST_SCOPE.reset(token)
 def test_google_claim_does_not_survive_request(self):
  token=REQUEST_SCOPE.set(RequestScope())
  try:bridge.google_lifecycle('claimed','qa');self.assertTrue(bridge.google_lifecycle('claimed_here','qa'))
  finally:REQUEST_SCOPE.reset(token)
  token=REQUEST_SCOPE.set(RequestScope())
  try:self.assertFalse(bridge.google_lifecycle('claimed_here','qa'))
  finally:REQUEST_SCOPE.reset(token)
 def test_mail_commits_reservation_before_one_send_and_never_retries_unknown(self):
  from backend import mail_delivery as mail,platform_api as api
  storage=FakeStorage();db=StorageDatabase(storage);db.initialize()
  storage.db.execute("INSERT INTO family_accounts(id,email,password_hash,registration_key,registration_digest,created_at)VALUES(1,'qa@example.test','disabled','qa','qa','2026-01-01')")
  db.run(lambda:self.enqueue(db,mail,api))
  calls=[]
  class Provider:
   def usage(self,at):return mail.Local().usage(at)
   def send(self,payload,event):
    self_check=storage.db.execute("SELECT state FROM mail_outbox").fetchone()[0]
    if self_check!='sending' or storage.depth:raise AssertionError('Send must follow durable reservation')
    calls.append(event);raise RuntimeError('synthetic timeout after possible acceptance')
  with tempfile.TemporaryDirectory()as tmp,patch.dict(os.environ,{'MAM_TOAN_MAIL_TOKEN_KEY_FILE':str(Path(tmp)/'signing.key'),'MAM_TOAN_RESET_BASE_URL':'https://5bmath.vn'}),patch.object(mail,'configuration',return_value={'available':True}),patch.object(bridge,'MailTransport',Provider):
   self.assertTrue(bridge.mail_tick(db));self.assertFalse(bridge.mail_tick(db))
  self.assertEqual(len(calls),1)
  self.assertEqual(storage.db.execute('SELECT state FROM mail_outbox').fetchone()[0],'unknown')
  self.assertIsNone(storage.db.execute('SELECT sender_claim FROM mail_settings').fetchone()[0])
 @staticmethod
 def enqueue(db,mail,api):
  with api.connect(db,True)as connection:mail.enqueue_reset(connection,connection.execute('SELECT * FROM family_accounts WHERE id=1').fetchone())
