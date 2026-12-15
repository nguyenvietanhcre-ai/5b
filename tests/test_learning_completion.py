import json,secrets,unittest
import test_platform_api as f
from backend import platform_api as api

class LessonCompletionTests(unittest.TestCase):
 setUpClass=classmethod(f.PlatformTests.setUpClass.__func__)
 tearDownClass=classmethod(f.PlatformTests.tearDownClass.__func__)
 user=f.PlatformTests.user
 def lesson(self,track):
  key='g5-'+track+'-completion-'+secrets.token_hex(6)
  with api.connect(self.path,True)as db:
   row=db.execute('SELECT *FROM lessons WHERE grade_id=5 LIMIT 1').fetchone();values={k:row[k]for k in row.keys()if k!='id'};values.update(client_key=key,presentation_json=api.packed({'learningTrack':track,'contentStatus':'outline'}));db.execute('INSERT INTO lessons('+','.join(values)+')VALUES('+','.join('?'for _ in values)+')',list(values.values()))
  return key
 def test_sgk_self_completion_is_owned_and_idempotent(self):
  c,state,*_=self.user();key=self.lesson('sgk');c.call('lessons/'+key+'/complete',{});c.call('lessons/'+key+'/complete',{})
  with api.connect(self.path)as db:
   self.assertEqual(db.execute('SELECT count(*)FROM lesson_progress p JOIN lessons l ON l.id=p.lesson_id WHERE l.client_key=?',(key,)).fetchone()[0],1)
  other,_,*_=self.user();self.assertNotIn(key,other.call('session')['state']['completed'])
 def test_preparing_advanced_placeholder_still_cannot_be_completed(self):
  c,*_=self.user();key=self.lesson('advanced')
  with self.assertRaises(api.APIError)as e:c.call('lessons/'+key+'/complete',{})
  self.assertEqual(e.exception.status,409)
