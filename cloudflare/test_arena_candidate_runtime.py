"""Real local Workerd F08-A gates and authenticated pairing on fake data only."""
import ast
import json
import secrets
import sys
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'cloudflare'),str(ROOT/'tests')]
import test_runtime as runtime
import test_arena_candidate_reads as fixtures
from backend.database import initialize
from backend import platform_api as api

PROBE='''    async def arena_candidate_probe(self,request):
        from backend import platform_api as api
        from backend.sql_metrics import scope
        from qa_arena_candidate_parts import precheck,rooms
        p=json.loads(await request.text())
        if not self.ready:
            self.database.initialize()
            self.ready=True
        if p.get('summary'):
            def counts():
                with api.connect(self.database)as db:
                    return {t:db.execute('SELECT count(*) FROM '+t).fetchone()[0]for t in('daily_usage','game_claim_requests','game_claims')}
            return Response.json(self.database.run(counts))
        os.environ['MAM_TOAN_ARENA_READ_BATCH_V1']=str(p['flag'])
        os.environ['MAM_TOAN_ARENA_CANDIDATES_V2']=str(p.get('selector',1))
        c=self.database.metrics
        c.configure(enabled=False,live_cursor=True)
        c.configure(enabled=True,live_cursor=True)
        with scope(c,'http.arena'):
            def check():
                with api.connect(self.database,True)as db:
                    candidates=rooms(p['n'])
                    if p.get('selection'):
                        for i,r in enumerate(candidates):r.update(code='QA'+str(i).zfill(5),difficulty=0,scope='weekly',public=i%3==0)
                    return precheck(db,candidates,action=p.get('action','quick'),body=p.get('body'))
            result=self.database.transaction(check)['result']
        return Response.json({'eligible':len(result),'metrics':c.snapshot()['series']['http.arena']})

'''


def run(port=21420):
    work=ROOT/'work';work.mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='arena-candidate-runtime-',dir=work))
    source=folder/'synthetic.sqlite3';initialize(source);api.seed_catalog(source)
    with api.connect(source,True)as db:fixtures.seed(db,500)
    payload,_=runtime.transfer_payload(source,folder)
    token=secrets.token_urlsafe(36)
    worker=runtime.LocalWorker(folder,port,token,secrets.token_urlsafe(36))
    tree=ast.parse((ROOT/'tests/test_arena_candidate_reads.py').read_text(encoding='utf-8'))
    parts='import ast,inspect,threading\nfrom types import SimpleNamespace\nfrom backend import platform_api as api,game_claims as claims\nfrom backend.learning_update import usage\n'
    parts+='\n\n'.join(ast.unparse(n)for n in tree.body if isinstance(n,ast.FunctionDef)and n.name in('precheck','rooms'))
    (worker.project/'runtime/qa_arena_candidate_parts.py').write_text(parts,encoding='utf-8')
    path=worker.project/'runtime/backend_worker.py';v=path.read_text(encoding='utf-8');needle='    async def _fetch(self, request):\n'
    assert v.count(needle)==1
    path.write_text(v.replace(needle,PROBE+needle+"        if urlsplit(request.url).path=='/__ops/arena-candidate-probe':return await self.arena_candidate_probe(request)\n",1),encoding='utf-8')
    path=worker.project/'wrangler.jsonc';v=json.loads(path.read_text());v['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1',MAM_TOAN_ARENA_CANDIDATES_V2='1',MAM_TOAN_ARENA_READ_BATCH_V1='1');path.write_text(json.dumps(v))
    records=[]
    try:
        worker.start();client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token}
        client.call('/__ops/import',payload,headers=auth)
        for n in(0,1,10,50,98,99,199,200,201,499,500):
            pair=[]
            for flag in(0,1):
                r=client.call('/__ops/arena-candidate-probe',{'n':n,'flag':flag},headers=auth)
                assert r['eligible']==n,r
                m=r['metrics'];assert m['rowsWritten']==m['unknownRows']==m['partialCursors']==0,m
                pair.append(m);records.append({'n':n,'flag':flag,**r})
            assert pair[1]['rowsRead']<=pair[0]['rowsRead'],(n,pair)
            if n>=50:assert pair[1]['execAttempts']<=64,(n,pair)
        selection=[]
        for n in(0,1,50,200,500):
            for action in('create','join','quick'):
                pair=[]
                for flag in(0,1):
                    r=client.call('/__ops/arena-candidate-probe',{'n':n,'flag':1,'selector':flag,'selection':True,'action':action,'body':{'code':'QA00000'}},headers=auth)
                    expected=n if flag==0 else 0 if action=='create' else min(1,n) if action=='join' else (n+5)//6
                    assert r['eligible']==expected,(n,action,flag,r)
                    m=r['metrics'];assert m['rowsWritten']==m['unknownRows']==m['partialCursors']==0,m
                    pair.append(m);selection.append({'n':n,'action':action,'selector':flag,**r})
                assert pair[1]['rowsRead']<=pair[0]['rowsRead'],(n,action,pair)
                assert pair[1]['execAttempts']<=pair[0]['execAttempts'],(n,action,pair)
        people=[]
        for i in range(3):
            person=runtime.HTTPClient(worker.origin)
            person.call('/api/v1/auth/register',{'login':'arena-qa-'+secrets.token_hex(8),'password':secrets.token_urlsafe(20),'name':'Học sinh QA','birthYear':api.academic()[0]-10})
            people.append(person)
        host=people[0].call('/api/v1/arena',{'action':'create','public':True,'scope':'weekly','requestKey':'qa-host-one'})
        people[1].call('/api/v1/arena',{'action':'create','public':False,'scope':'weekly','requestKey':'qa-host-two'})
        body={'action':'quick','scope':'weekly','requestKey':'qa-guest-once'}
        result=people[2].call('/api/v1/arena',body);assert result['code']==host['code']
        counts=client.call('/__ops/arena-candidate-probe',{'summary':True},headers=auth)
        replay=people[2].call('/api/v1/arena',body)
        assert replay['gameClaim']['claimId']==result['gameClaim']['claimId']
        assert client.call('/__ops/arena-candidate-probe',{'summary':True},headers=auth)==counts
        assert counts['daily_usage']==2 and counts['game_claim_requests']==3,counts
        out={'passed':True,'syntheticOnly':True,'actualLocalWorkerd':True,'records':records,'selection':selection,'liveCounterV2QAOnly':True,'authenticatedPairingWithTwoWaitingRooms':True,'replayNoDoubleCharge':True,'counts':counts,'paidCalls':0}
        (folder/'RESULT.json').write_text(json.dumps(out,indent=2));print(json.dumps({'passed':True,'cases':len(records),'fullHTTPPairReplay':True,'receipt':str(folder/'RESULT.json')}),flush=True)
        return out
    finally:worker.stop()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=21420)
    run(parser.parse_args().port)
