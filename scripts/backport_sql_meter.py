"""Reproduce SQL observation and complete-result reads for the pinned public legacy bundle.

This stages local files only. It never uploads, migrates, imports tenant data,
changes bindings or reads a Cloudflare credential. Private deployed assets stay
in the operator's local work directory and are not part of the Git patch.
"""
import argparse
import ast
import hashlib
import json
import shutil
from pathlib import Path

BASE_VERSION = '3e48f7b1-237c-4cf7-b041-ed4819a3485e'
CORE_HASHES = {
    'backend_worker.py': 'ec567a07c2a9183c825b9137b24df019aa2fbb77735260370682173675dad8ec',
    'sqlite_storage.py': '6255b0f6afdaac517521dd79d846500a649338d0eeb5e2d28710437df8aa58b7',
    'python_modules/workers/rpc.py': 'ea2e4e8b9bcc284edccf4c2786218fa049b684fad114e2d41acb4b00bbd5b55d',
}
ADDED = {'backend/sql_metrics.py': 'backend/sql_metrics.py',
         'sql_meter.py': 'cloudflare/sql_meter.py',
         'cursor_stats.mjs': 'cloudflare/cursor_stats.mjs'}
# Static wrapper from the independently tested legacy candidate.
FETCH_WRAPPER = '''    async def fetch(self, request):
        self.database.metrics.prepare_reader(force_module=self.database.bulk_read)
        label=metric_route(urlsplit(request.url).path)
        with metric_scope(self.database.metrics,label):
            if urlsplit(request.url).path=='/__ops/sql-metrics':
                headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}
                if str(request.method)!='GET':
                    response=Response.json({'error':'API không tồn tại.'},status=404,headers=headers)
                else:
                    try:transfer.authorize(self.env,request.headers,importing=False)
                    except APIError as error:response=Response.json({'error':str(error)},status=error.status,headers=headers)
                    else:
                        payload=self.database.metrics.snapshot()
                        # The old adapter has no modern memo/replay event hooks.
                        # Never present their default zeroes as observed events.
                        payload['coverage']='cloud-root-sql; legacy route/alarm scopes'
                        payload['unsupportedCounters']=['memoHits','memoMisses','replays']
                        for row in payload['series'].values():
                            for name in payload['unsupportedCounters']:row.pop(name,None)
                        response=Response.json(payload,headers=headers)
            else:response=await self._unmetered_fetch(request)
            try:
                if int(response.status)>=400:safe_add(self.database.metrics,label,httpErrors=1)
            except Exception:pass
            return response

    async def _unmetered_fetch(self, request):
'''


def replace_once(code, before, after):
    if code.count(before) != 1:
        raise ValueError('Legacy source does not match the reviewed patch boundary')
    return code.replace(before, after, 1)


def transform_adapter(code):
    code = replace_once(code, 'from pathlib import Path\n',
                        'from pathlib import Path\nfrom sql_meter import wrap, CloudCollector\n')
    code = replace_once(code, '        self.storage, self.arena = storage, arena',
                        '        self.metrics = CloudCollector()\n'
                        '        self.bulk_read = False\n'
                        '        self.storage, self.arena = wrap(storage,self.metrics), arena')

    return replace_once(code, '            cursor = self.database.storage.sql.exec(sql, *values)\n            names = list(cursor.columnNames)\n            rows = list(cursor.raw())',
                        '            materialized = self.database.storage.sql.materialize(sql,*values) if self.database.bulk_read else None\n            if materialized is None:\n                cursor = self.database.storage.sql.exec(sql, *values)\n                names = list(cursor.columnNames)\n                rows = list(cursor.raw())\n            else:\n                names,rows = materialized')


def transform_worker(code):
    code = replace_once(code, 'from sqlite_storage import StorageDatabase\n',
                        'from sqlite_storage import StorageDatabase\n'
                        'from backend.sql_metrics import scope as metric_scope, route as metric_route, safe_add\n')
    line = '        self.database = StorageDatabase(ctx.storage, self.arena)'
    code = replace_once(code, line, line + "\n        self.database.metrics.configure(enabled=getattr(env,'MAM_TOAN_SQL_METRICS','0')=='1',live_cursor=getattr(env,'MAM_TOAN_SQL_LIVE_CURSOR_V2','0')=='1')")
    config = "        self.database.metrics.configure(enabled=getattr(env,'MAM_TOAN_SQL_METRICS','0')=='1',live_cursor=getattr(env,'MAM_TOAN_SQL_LIVE_CURSOR_V2','0')=='1')"
    code = replace_once(code, config, config + "\n        self.database.bulk_read = getattr(env,'MAM_TOAN_SQL_LEGACY_BULK_READ_V1','0')=='1'")
    code = replace_once(code, '    async def alarm(self):\n',
                        "    async def alarm(self):\n"
                        "        self.database.metrics.prepare_reader(force_module=self.database.bulk_read)\n"
                        "        with metric_scope(self.database.metrics,'job.alarm'):\n"
                        "            return await self._unmetered_alarm()\n\n"
                        "    async def _unmetered_alarm(self):\n")
    header = '    async def fetch(self, request):\n'
    if code.count(header) != 2:
        raise ValueError('Expected the reviewed DO and edge fetch methods')
    if not FETCH_WRAPPER:
        raise ValueError('Reviewed fetch wrapper is missing')
    return code.replace(header, FETCH_WRAPPER, 1)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage(legacy_source, output, repo):
    source = Path(legacy_source).resolve(strict=True)
    output = Path(output).resolve()
    repo = Path(repo).resolve(strict=True)
    if output.exists() or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError('Use a new isolated output directory')
    entries = list(source.rglob('*'))
    if any(p.is_symlink() for p in entries):
        raise ValueError('Symlinks are outside the pinned bundle contract')
    files = [p for p in entries if p.is_file()]
    if len(files) != 713 or any(digest(source / name) != value for name, value in CORE_HASHES.items()):
        raise ValueError('Expected the pinned F09 public bundle and SDK')
    if any((source / name).exists() for name in ADDED):
        raise ValueError('Do not overwrite previously installed telemetry')
    changed = {'sqlite_storage.py': transform_adapter((source / 'sqlite_storage.py').read_text(encoding='utf-8')),
               'backend_worker.py': transform_worker((source / 'backend_worker.py').read_text(encoding='utf-8'))}
    for code in changed.values():
        ast.parse(code)
    for name in ADDED.values():
        if not (repo / name).is_file():
            raise ValueError('Missing reviewed shared telemetry module')
    # All guards run before creating the candidate directory.
    shutil.copytree(source, output)
    for name, code in changed.items():
        (output / name).write_text(code, encoding='utf-8')
    for name, relative in ADDED.items():
        shutil.copyfile(repo / relative, output / name)
    protected = [p for p in files if p.relative_to(source).as_posix() not in changed]
    if any(digest(p) != digest(output / p.relative_to(source)) for p in protected):
        raise ValueError('Unreviewed module change; keep the output for inspection')
    return {'stagedOnly': True, 'basePublicVersion': BASE_VERSION,
            'baseModules': 713, 'candidateModules': 716,
            'changed': {n: digest(output / n) for n in changed},
            'added': {n: digest(output / n) for n in ADDED},
            'allOtherModulesByteIdentical': len(protected),
            'SDKUnchanged': True, 'schemaAndPolicyAndSourceManifestUnchanged': True,
            'productionChanged': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('legacy_source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    print(json.dumps(stage(args.legacy_source, args.output, args.repo), indent=2))


if __name__ == '__main__':
    main()
