"""End-to-end cache, SQL read accounting, epoch and maintenance on fake data."""
import argparse,json,os,secrets,subprocess,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from test_runtime import LocalWorker,HTTPClient,fixture_database,transfer_payload


def run(port):
    root=Path(__file__).resolve().parents[1]
    temporary=Path(os.environ.get('FIVEBMATH_TEST_WORK_ROOT',root/'work'/'tmp_test'))
    temporary.mkdir(parents=True,exist_ok=True)
    directory=Path(tempfile.mkdtemp(prefix='public-cache-',dir=temporary))
    worker=None
    try:
        source,fixture,_=fixture_database(directory)
        payload,_=transfer_payload(source,directory)
        token=secrets.token_urlsafe(36)
        worker=LocalWorker(directory,port,token,secrets.token_urlsafe(40))
        config_path=worker.project/'wrangler.jsonc'
        config=json.loads(config_path.read_text(encoding='utf8'))
        config['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1',MAM_TOAN_IDLE_WORKERS_V1='1')
        config_path.write_text(json.dumps(config),encoding='utf8')
        worker.start()
        HTTPClient(worker.origin).call('/__ops/import',payload,headers={'Authorization':'Bearer '+token})
        environment=dict(os.environ,FIVEBMATH_QA_OPERATOR=token,FIVEBMATH_QA_ADMIN=json.dumps(fixture['admin']))
        command=[os.environ.get('NODE_BIN','node'),str(root/'cloudflare/test_public_cache_gateway_runtime.cjs'),worker.origin,str(directory/'gateway-report.json')]
        subprocess.run(command,check=True,env=environment)
        report=json.loads((directory/'gateway-report.json').read_text(encoding='utf8'))
        assert report['passed'] and report['warmHttpRowsRead']==0
        print(json.dumps({'passed':True,'evidence':str(directory),'uncachedRowsRead':report['uncachedHttpRowsRead'],'warmRowsRead':report['warmHttpRowsRead']}))
        return 0
    except Exception as error:
        print(json.dumps({'passed':False,'error':type(error).__name__+': '+str(error),'evidence':str(directory)}))
        return 1
    finally:
        if worker:worker.stop()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=19955)
    raise SystemExit(run(parser.parse_args().port))
