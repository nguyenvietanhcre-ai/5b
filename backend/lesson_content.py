"""Lesson reading copy approved from the owner's 495-entry Markdown file."""
from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def catalogue():
    value = json.loads(Path(__file__).with_name('lesson-content-v1.json').read_text(encoding='utf-8'))
    rows = value['lessons']
    if (value.get('schemaVersion') != 1 or len(rows) != 495
            or len({row['id'] for row in rows}) != 495
            or any(type(row['grade']) is not int or row['grade'] not in range(1, 6)
                   or row['track'] not in ('SGK', 'CDNC')
                   or not isinstance(row['title'], str) or not row['title'].strip()
                   or not isinstance(row['description'], str) or not row['description'].strip()
                   for row in rows)):
        raise ValueError('Invalid approved lesson content catalogue')
    return value


@lru_cache(maxsize=1)
def _index():
    return {row['id']: row for row in catalogue()['lessons']}


def get(identity, grade, track):
    row = _index().get(identity)
    return row if row and row['grade'] == grade and row['track'] == track else None


def apply_sgk(lesson):
    row = get(lesson.get('id'), lesson.get('grade'), 'SGK')
    if row:
        lesson.update(title=row['title'], description=row['description'],
                      theory=row['description'], body=[{'type': 'text', 'text': row['description']}])
