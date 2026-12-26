import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import dictionary_videos as videos, platform_api as api, youtube_lessons as youtube
from backend.lesson_resources import lesson_video


class YouTubeLessonTests(unittest.TestCase):
    def test_catalogue_has_exact_unique_curriculum_and_grade_boundaries(self):
        rows = youtube.catalogue()['videos']
        self.assertEqual(len(rows), 495)
        for grade, sgk_count, cdnc_count in [(1, 42, 20), (2, 75, 23), (3, 81, 24), (4, 73, 25), (5, 75, 57)]:
            for track, count in [('SGK', sgk_count), ('CDNC', cdnc_count)]:
                chosen = [row for row in rows if row['grade'] == grade and row['track'] == track]
                self.assertEqual(len(chosen), count)
                start = 0 if (grade, track) == (1, 'SGK') else 1
                self.assertEqual(sorted(row['number'] for row in chosen), list(range(start, start + count)))
        self.assertIsNone(youtube.lesson('g3-sgk-b81', 5, 'SGK'))
        self.assertEqual(lesson_video({'id': 'g3-sgk-b81', 'grade': 3}, '')['href'], 'https://youtu.be/TTV8po5dosc')
        self.assertIsNone(lesson_video({'id': 'unknown', 'grade': 3}, ''))

    def test_public_dictionary_needs_no_private_files_and_keeps_owned_progress(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript('CREATE TABLE students(id INTEGER PRIMARY KEY); INSERT INTO students VALUES(1); INSERT INTO students VALUES(2);')
        db.executescript((Path(videos.__file__).parent / 'migrations/0066_dictionary_video_progress.sql').read_text())
        grade, role = 5, 'VIP'
        def permissions(*args, paid=False):
            if paid and role == 'Free':
                raise api.APIError('VIP required', 403)
            return grade, role
        with patch.object(videos, '_permissions', side_effect=permissions), patch.object(videos, '_root', side_effect=videos.NotReady), patch.object(videos, '_ready', side_effect=AssertionError('No private file should be read')):
            session = {'student_id': 1}
            # Use the canonical row, independent of its historical ID spelling.
            row = next(r for r in youtube.dictionary_catalogue()['videos'] if r['grade'] == 5 and r['number'] == 4)
            path = videos.PREFIX + '/' + row['id']
            result, status = videos.request(None, db, session, 'GET', videos.PREFIX, {})
            self.assertEqual(status, 200)
            self.assertEqual(len(result['videos']), 57)
            playback, _ = videos.request(None, db, session, 'POST', path + '/playback', {})
            self.assertEqual(playback['playback']['url'], 'https://youtu.be/wJlr4XbqryE')
            for _ in range(2):
                videos.request(None, db, session, 'POST', path + '/complete', {})
            self.assertEqual(db.execute('SELECT video_sha256 FROM dictionary_video_progress_v1').fetchall(), [(row['sha256'],)])
            other, _ = videos.request(None, db, {'student_id': 2}, 'GET', videos.PREFIX, {})
            self.assertFalse(next(r for r in other['videos'] if r['id'] == row['id'])['completed'])
            with self.assertRaises(api.APIError):
                videos.request(None, db, session, 'POST', path + '/complete', {'student_id': 2})
            grade = 4
            with self.assertRaises(api.APIError):
                videos.request(None, db, session, 'POST', path + '/playback', {})
            grade, role = 5, 'Free'
            free, _ = videos.request(None, db, session, 'GET', videos.PREFIX, {})
            self.assertTrue(all(not row['accessible'] for row in free['videos']))
            with self.assertRaises(api.APIError):
                videos.request(None, db, session, 'POST', path + '/playback', {})

    def test_changed_private_media_is_not_replaced_with_old_public_link(self):
        row = dict(youtube.dictionary_catalogue()['videos'][0])
        self.assertIsNotNone(youtube.dictionary_video(row))
        row['sha256'] = '0' * 64
        self.assertIsNone(youtube.dictionary_video(row))
