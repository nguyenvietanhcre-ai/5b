"""Static bytes must remain available when both normal mutation slots are busy."""
import asyncio,threading,unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend.asgi_server import Application,RequestHandler

class StaticAssetLaneTests(unittest.IsolatedAsyncioTestCase):
 async def test_assets_do_not_wait_for_two_busy_mutation_requests(self):
  app=Application(SimpleNamespace());ready=threading.Event();release=threading.Event();lock=threading.Lock();count=0
  def reply(handler):
   nonlocal count
   if handler.path.startswith('/api/'):
    with lock:
     count+=1
     if count==2:ready.set()
    release.wait(5)
   handler.send_response(200);handler.send_header('Content-Length','2');handler.end_headers();handler.wfile.write(b'ok')
  async def request(path,method='GET'):
   messages=[]
   async def receive():return {'type':'http.request','body':b'','more_body':False}
   async def send(message):messages.append(message)
   await app({'type':'http','method':method,'path':path,'raw_path':path.encode(),'headers':[(b'content-length',b'0')],'http_version':'1.1'},receive,send)
   return messages
  tasks=[]
  try:
   with patch.object(RequestHandler,'do_POST',reply),patch.object(RequestHandler,'do_GET',reply):
    tasks=[asyncio.create_task(request('/api/v1/stall','POST')) for _ in range(2)]
    try:
     self.assertTrue(await asyncio.to_thread(ready.wait,2),'Both mutation slots must be occupied')
     result=await asyncio.wait_for(request('/styles.css'),timeout=1)
     self.assertEqual(result[0]['status'],200);self.assertEqual(result[1]['body'],b'ok')
     self.assertFalse(release.is_set(),'Asset completed while both mutations remained blocked')
    finally:
     release.set();await asyncio.gather(*tasks,return_exceptions=True)
  finally:release.set();app.close()
