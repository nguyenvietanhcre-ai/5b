import base64,io,json,sqlite3,unittest
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from backend import ai_feedback as ai,ai_runtime as runtime

class AIUploadTests(unittest.TestCase):
 def image(self,size=(300,400)):
  b=io.BytesIO();Image.new('RGB',size,'white').save(b,format='PNG')
  return {'mime':'image/png','data':base64.b64encode(b.getvalue()).decode()}
 def test_custom_upload_is_validated_and_normalized(self):
  body=runtime.validate_create({'mode':'image','image':self.image()},ai.PROBLEMS['g5-remainders-11'],True)
  raw,mime=ai.image_payload(body['image']);self.assertEqual(mime,'image/jpeg')
  with Image.open(io.BytesIO(raw)) as image:self.assertEqual(image.size,(300,400));self.assertFalse(image.getexif())
 def test_fake_image_and_client_flag_do_not_bypass_validation(self):
  with self.assertRaises(ai.api.APIError):runtime.validate_create({'mode':'image','image':{'mime':'image/png','data':base64.b64encode(b'\x89PNG\r\n\x1a\nnot an image').decode()}},ai.PROBLEMS['g5-remainders-11'],True)
  with self.assertRaises(ai.api.APIError):runtime.validate_create({'mode':'image','image':self.image()},ai.PROBLEMS['g5-remainders-11'],False)
 def test_typed_editing_only_in_local_author_test(self):
  p=ai.PROBLEMS['g5-remainders-11'];body={'mode':'typed','text':'Tôi xét các số N + 4 là bội của 693.'}
  self.assertEqual(runtime.validate_create(body,p,True),body)
  with self.assertRaises(ai.api.APIError):runtime.validate_create(body,p,False)
  db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row;db.executescript(ai.SCHEMA+runtime.SCHEMA)
  try:
   a=ai.create(db,1,5,{'problemKey':p['key'],'mode':'image','image':self.image(),'requestKey':'upload-test-001'})
   runtime.validate_submission(db,ai.owned(db,1,a['id']),'Bản đọc đã sửa bởi người thử.',True)
   with self.assertRaises(ai.api.APIError):runtime.validate_submission(db,ai.owned(db,1,a['id']),'Bản đọc đã sửa bởi người thử.',False)
  finally:db.close()
 def test_author_test_is_server_controlled_and_native_only(self):
  with patch.object(runtime,'enabled',return_value=True),patch.object(runtime.provider,'configured',return_value=True):
   self.assertTrue(runtime.author_test(SimpleNamespace(server=SimpleNamespace(native_python_backend=True))))
   self.assertFalse(runtime.author_test(SimpleNamespace(server=SimpleNamespace(native_python_backend=False))))
  self.assertFalse(runtime.metadata(True)['syntheticOnly']);self.assertTrue(runtime.metadata(False)['syntheticOnly'])
