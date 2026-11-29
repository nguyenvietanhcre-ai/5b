"""Retired endpoint; historical reward records remain available in backups."""
from .platform_api import APIError

def confirm_support(db, user, identity, body):
    raise APIError('Chức năng này đã ngừng sử dụng.', 410)
