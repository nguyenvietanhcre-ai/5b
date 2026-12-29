import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from backend import dictionary_videos as videos, lesson_content, platform_api as api, youtube_lessons


class LessonContentTests(unittest.TestCase):
    def test_approved_content_matches_all_video_identities_and_grades(self):
        content = lesson_content.catalogue()
        rows = content['lessons']
        self.assertEqual(content['sourceSha256'], '68a826ecd16c047ccdf4c4318c3e48412276cebe21f9d868bffb6354f3163601')
        self.assertEqual({(r['id'], r['grade'], r['track']) for r in rows},
                         {(r['id'], r['grade'], r['track']) for r in youtube_lessons.catalogue()['videos']})
        self.assertIsNone(lesson_content.get('g1-sgk-b00', 5, 'SGK'))
        self.assertIsNone(lesson_content.get('g1-sgk-b00', 1, 'CDNC'))
        self.assertIn('trừ cho 0', lesson_content.get('g1-sgk-b11', 1, 'SGK')['description'])
        self.assertIn('vẽ hai đường thẳng vuông góc', lesson_content.get('g4-sgk-b28', 4, 'SGK')['title'])
        self.assertIn('vẽ hai đường thẳng song song', lesson_content.get('g4-sgk-b30', 4, 'SGK')['title'])

    def test_real_sgk_projection_updates_reading_without_changing_video_identity_or_revision(self):
        for entry in lesson_content.catalogue()['lessons']:
            if entry['track'] != 'SGK':
                continue
            source = dict(presentation_json='{}', client_key=entry['id'], grade_id=entry['grade'],
                          title='Previous title', week_no=1, topic_client='topic',
                          body_json=json.dumps([{'type': 'text', 'text': 'Previous reading'}]),
                          revision=12, video_ref='')
            result = api.lesson_payload(source)
            self.assertEqual(result['title'], entry['title'])
            self.assertEqual(result['description'], entry['description'])
            self.assertEqual(result['body'], [{'type': 'text', 'text': entry['description']}])
            self.assertEqual((result['id'], result['grade'], result['revision']), (entry['id'], entry['grade'], 12))
            self.assertEqual(result['videoRef'], youtube_lessons.href(youtube_lessons.lesson(entry['id'], entry['grade'], 'SGK')))
        other = dict(id='unrelated-lesson', grade=1, title='Existing', body=['Keep'])
        lesson_content.apply_sgk(other)
        self.assertEqual(other, dict(id='unrelated-lesson', grade=1, title='Existing', body=['Keep']))

    def test_dictionary_reading_preserves_membership_and_owned_completion(self):
        with sqlite3.connect(':memory:') as db:
            db.executescript('CREATE TABLE students(id INTEGER PRIMARY KEY); INSERT INTO students VALUES(1); INSERT INTO students VALUES(2);')
            db.executescript((Path(videos.__file__).parent / 'migrations/0066_dictionary_video_progress.sql').read_text())
            chosen = next(r for r in lesson_content.catalogue()['lessons'] if r['track'] == 'CDNC')
            media = youtube_lessons.lesson(chosen['id'], chosen['grade'], 'CDNC')
            db.execute('INSERT INTO dictionary_video_progress_v1 VALUES(?,?,?,?)', (1, chosen['id'], media['sha256'], api.stamp()))
            for grade in range(1, 6):
                with patch.object(videos, '_permissions', return_value=(grade, 'Free')), patch.object(videos, '_root', side_effect=videos.NotReady):
                    result, status = videos.request(None, db, {'student_id': 1}, 'GET', videos.PREFIX, {})
                    self.assertEqual(status, 200)
                    for row in result['videos']:
                        expected = lesson_content.get(row['id'], grade, 'CDNC')
                        self.assertEqual((row['title'], row['description']), (expected['title'], expected['description']))
                        self.assertFalse(row['accessible'])
                        self.assertEqual(row['completed'], row['id'] == chosen['id'])
                    other, _ = videos.request(None, db, {'student_id': 2}, 'GET', videos.PREFIX, {})
                    self.assertTrue(all(not r['completed'] for r in other['videos']))
