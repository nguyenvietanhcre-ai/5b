import io,sqlite3,unittest
from pathlib import Path
from unittest.mock import patch
from backend import dictionary_videos as videos,platform_api as api

class DictionaryProgressTests(unittest.TestCase):
 def setUp(self):
  self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close);self.db.execute('PRAGMA foreign_keys=ON');self.db.executescript('CREATE TABLE students(id INTEGER PRIMARY KEY);INSERT INTO students VALUES(1);INSERT INTO students VALUES(2);')
  self.db.executescript((Path(videos.__file__).parent/'migrations/0066_dictionary_video_progress.sql').read_text())
  self.row={'id':'g5-l5-cd01-d01','grade':5,'dictionaryTypeCode':'L5_CD01_D01','sha256':'a'*64}
  for name,value in [('_permissions',lambda *a,**k:(5,'VIP')),('_root',lambda *a:Path('.')),('_catalogue',lambda *a:{'videos':[self.row]}),('_ready',lambda *a:(io.BytesIO(b'media'),5,240))]:
   p=patch.object(videos,name,side_effect=value);p.start();self.addCleanup(p.stop)
 def call(self,student,action='',body=None):
  return videos.request(None,self.db,{'student_id':student},'POST' if action else 'GET',videos.PREFIX+('/'+self.row['id']+'/'+action if action else ''),{} if body is None else body)[0]
 def test_completion_is_owned_idempotent_and_reported_in_catalogue(self):
  self.assertFalse(self.call(1)['videos'][0]['completed']);self.call(1,'complete');self.call(1,'complete');self.assertTrue(self.call(1)['videos'][0]['completed']);self.assertFalse(self.call(2)['videos'][0]['completed']);self.assertEqual(self.db.execute('SELECT count(*) FROM dictionary_video_progress_v1').fetchone()[0],1)
 def test_changed_media_requires_its_own_completion_and_keeps_old_record(self):
  self.call(1,'complete');self.row['sha256']='b'*64;self.assertFalse(self.call(1)['videos'][0]['completed']);self.call(1,'complete');self.assertEqual(self.db.execute('SELECT count(*) FROM dictionary_video_progress_v1').fetchone()[0],2)
 def test_invalid_body_and_other_grade_cannot_record_progress(self):
  with self.assertRaises(api.APIError):self.call(1,'complete',{'student_id':2})
  self.row['grade']=4
  with self.assertRaises(api.APIError):self.call(1,'complete')
  self.assertEqual(self.db.execute('SELECT count(*) FROM dictionary_video_progress_v1').fetchone()[0],0)
