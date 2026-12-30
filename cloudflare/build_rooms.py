"""Build the small Game Worker from explicit source files; no DB or SDK copy."""
from pathlib import Path
import hashlib
import json
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ('__init__.py', 'api_errors.py', 'game_engine_api.py', 'arena.py',
           'answers.py', 'content.py', 'nickname_policy.py', 'nickname-policy.json',
           'group_games.py', 'group_game_bots.py', 'room_protocol.py',
           'room_store.py', 'room_engine.py', 'room_directory.py', 'room_listing.py', 'room_bot.py', 'bot_checkpoint.py', 'room_receipts.py', 'room_boss.py', 'boss_core.py', 'boss_decks.py', 'boss_packets.py', 'sql_metrics.py')
CLOUD = ('room_worker.py', 'room_sql.py', 'sqlite_storage.py', 'sql_meter.py', 'cursor_stats.mjs')


def build(destination):
    destination = Path(destination).resolve()
    if not destination.is_relative_to(ROOT) or destination == ROOT:
        raise ValueError('Game build must stay in this checkout')
    destination.mkdir(parents=True, exist_ok=True)
    manifest = []
    for folder, names in (('backend', BACKEND), ('cloudflare', CLOUD)):
        for name in names:
            source = ROOT / folder / name
            target = destination / ('backend/' + name if folder == 'backend' else name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            manifest.append({'path': target.relative_to(destination).as_posix(),
                             'sha256': hashlib.sha256(target.read_bytes()).hexdigest(), 'bytes': target.stat().st_size})
    (destination / 'room-build.json').write_text(json.dumps({'protocol': 1, 'modules': manifest}, indent=2), encoding='utf-8')
    return manifest


if __name__ == '__main__':
    manifest = build(sys.argv[1])
    print(json.dumps({'files': len(manifest), 'bytes': sum(r['bytes'] for r in manifest), 'librariesCopied': 0, 'databasesCopied': 0}))
