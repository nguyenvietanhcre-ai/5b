"""Reviewed public video references, shared by Native and the Python Worker."""
from functools import lru_cache
import json
from pathlib import Path
import re


@lru_cache(maxsize=1)
def catalogue():
    value = json.loads(Path(__file__).with_name('youtube-lesson-catalogue.json').read_text(encoding='utf-8'))
    rows = value['videos']
    if (value.get('schemaVersion') != 1 or len(rows) != 495
            or len({row['id'] for row in rows}) != 495
            or len({row['videoId'] for row in rows}) != 495
            or any(type(row['grade']) is not int or row['grade'] not in range(1, 6)
                   or row['track'] not in ('SGK', 'CDNC')
                   or not re.fullmatch(r'[A-Za-z0-9_-]{11}', row['videoId']) for row in rows)):
        raise ValueError('Invalid reviewed YouTube lesson catalogue')
    return value


@lru_cache(maxsize=1)
def _index():
    return {row['id']: row for row in catalogue()['videos']}


def lesson(identity, grade, track):
    row = _index().get(identity)
    return row if row and row['grade'] == grade and row['track'] == track else None


def href(row):
    return 'https://youtu.be/' + row['videoId']


def dictionary_catalogue():
    return {'schemaVersion': 1, 'videos': [dict(row, status='ready')
            for row in catalogue()['videos'] if row['track'] == 'CDNC']}


def dictionary_video(row):
    reviewed = lesson(row.get('id'), row.get('grade'), 'CDNC')
    if (reviewed and row.get('sha256') == reviewed['sha256']
            and row.get('dictionaryTypeCode') == reviewed['dictionaryTypeCode']):
        return reviewed
    return None
