"""ASGI + real frontend/family auth on loopback; generated minimal DB only."""
import json,os,secrets,subprocess,sys,time,hashlib,importlib.util
from pathlib import Path
from types import SimpleNamespace
from urllib.request import build_opener,ProxyHandler

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
PORT=19866


def serve(database,directory):
    provenance=json.loads((directory/'SYNTHETIC-PROVENANCE.json').read_text(encoding='utf-8'))
    if provenance.get('purpose')!='generated-phase-c-family-browser' or hashlib.sha256(database.read_bytes()).hexdigest()!=provenance['databaseSha256']:
        raise ValueError('Generated fixture provenance mismatch')
    from backend import server,asgi_server
    original=server.configure_runtime
    def configure(runtime,args):
        original(runtime,args)
        # Docker publishes this QA port only on the host's loopback interface.
        if os.environ.get('FIVEBMATH_QA_DOCKER')=='1':runtime.server_address=('127.0.0.1',PORT)
        runtime.qa_arena_enabled=True
        runtime.qa_arena_source=SimpleNamespace(qa_only=True,purpose='arena-duel-QA',metadata=lambda:{'qaOnly':True,'ready':True},questions=lambda *_:[{'id':'synthetic-browser-'+str(n),'text':'1 + 1 = ?','answer':'2','difficulty':0,'responseMode':'input'}for n in range(20)])
        runtime.qa_arena_bot_source=SimpleNamespace(qa_only=True,purpose='arena-bot-qa',metadata=lambda:{'qaOnly':True,'purpose':'arena-bot-qa'},questions=runtime.qa_arena_source.questions)
        from backend.group_games import QuestionSource
        from backend.group_game_bots import BotGroupGames
        source=QuestionSource([{'id':'synthetic-browser-group-'+str(n),'revision':1,'purpose':'group-games','grade':5,'text':'1 + 1 = ?','answer':'2','answerKind':'number','responseMode':'typed'}for n in range(20)],qa_only=True,revision='synthetic-browser-v1')
        runtime.group_games=BotGroupGames(source,policy_approved=True,qa_only=True)
    server.configure_runtime=configure
    os.environ.update(MAM_TOAN_ROOM_ROUTING_V1='1',MAM_TOAN_ROOM_NEW_GAMES_V1='duel,capture_flag,duel_bot,boss',MAM_TOAN_ROOM_DIRECTORY=str(directory/'rooms'),MAM_TOAN_CLEAN_LIBRARY='0',MAM_TOAN_IDLE_WORKERS_V1='1')
    asgi_server.run(SimpleNamespace(host='0.0.0.0'if os.environ.get('FIVEBMATH_QA_DOCKER')=='1'else'127.0.0.1',port=PORT,database=database))


def main():
    if '--serve'in sys.argv:return serve(Path(sys.argv[-2]),Path(sys.argv[-1]))
    from backend.database import initialize
    from backend import platform_api as api
    from backend.arena import Arena
    from backend.website_legal import VERSION
    from test_family_referrals_v4 import FamilyClient
    from unittest.mock import patch
    project=Path('F:/ChatGPT Math Project')if os.name=='nt'else ROOT
    directory=ROOT/'tmp_test'/('native-room-browser-'+str(int(time.time())));directory.mkdir(parents=True)
    database=directory/'generated.sqlite3';initialize(database);api.initialize_catalog(database)
    server=SimpleNamespace(database_path=database,review_upgrades=False,arena=Arena())
    families=[]
    with patch.object(api,'ITERATIONS',1000):
        for n in range(2):
            email=f'synthetic-phase-c-{n}@example.test';password=secrets.token_urlsafe(20)
            client=FamilyClient(server)
            client.call('register',{'email':email,'password':password,'requestKey':secrets.token_hex(16),'legalConsent':{'accepted':True,'version':VERSION,'name':'Ba mẹ QA','contact':email,'role':'parent'}})
            child=client.call('children/add',{'name':'Mầm QA '+str(n),'age':10,'requestKey':secrets.token_hex(16)})
            families.append({'email':email,'password':password,'childId':child['addedChildId']})
    with api.connect(database,True)as db:
        db.execute('CREATE TABLE group_games_qa_owner(label TEXT NOT NULL)');db.execute("INSERT INTO group_games_qa_owner VALUES('group-games-qa-new-synthetic-only')")
    fixture=directory/'synthetic-input.json';fixture.write_text(json.dumps({'origin':'http://127.0.0.1:'+str(PORT),'families':families,'directory':str(directory)}),encoding='utf-8')
    (directory/'SYNTHETIC-PROVENANCE.json').write_text(json.dumps({'purpose':'generated-phase-c-family-browser','generator':Path(__file__).name,'generatorSha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'databaseSha256':hashlib.sha256(database.read_bytes()).hexdigest(),'families':2,'students':2,'realDatabaseCopied':False}),encoding='utf-8')
    environment=dict(os.environ,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',NODE_PATH=str(project/'node_modules'))
    log=(directory/'server.log').open('wb');process=None;docker=None
    try:
        if importlib.util.find_spec('uvicorn')is None and os.name=='nt':
            docker='C:/Program Files/Docker/Docker/resources/bin/docker.exe'
            command=[docker,'run','--rm','--name','5bmath-rooms-browser-qa-20261230','-p','127.0.0.1:19866:19866',
                     '--mount',f'type=bind,source={directory},target=/qa',
                     '--mount',f'type=bind,source={Path(__file__).resolve()},target=/app/cloudflare/test_room_native_browser.py,readonly',
                     '--mount',f'type=bind,source={ROOT/"backend/server.py"},target=/app/backend/server.py,readonly',
                     '-e','FIVEBMATH_QA_DOCKER=1','--entrypoint','python','5bmath-room-phase-c:qa-20261230','-B','/app/cloudflare/test_room_native_browser.py','--serve','/qa/generated.sqlite3','/qa']
        else:command=[sys.executable,'-B',__file__,'--serve',str(database),str(directory)]
        process=subprocess.Popen(command,cwd=ROOT,env=environment,stdout=log,stderr=subprocess.STDOUT,**({'creationflags':subprocess.CREATE_NO_WINDOW}if os.name=='nt'else{'start_new_session':True}))
        opener=build_opener(ProxyHandler({}));deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            if process.poll()is not None:raise RuntimeError('Generated ASGI server exited; inspect its log')
            try:
                with opener.open('http://127.0.0.1:'+str(PORT)+'/api/health',timeout=1)as response:
                    if response.status==200:break
            except Exception:time.sleep(.2)
        else:raise RuntimeError('Generated ASGI server not ready')
        node=Path('C:/Users/ANHNV/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe')if os.name=='nt'else Path(__import__('shutil').which('node'))
        subprocess.run([str(node),str(ROOT/'cloudflare/test_room_native_browser.cjs'),str(fixture)],cwd=ROOT,env=environment,check=True)
        result=json.loads((directory/'REPORT.json').read_text(encoding='utf-8'))
        target=project/'docs/chat/sql-phase-c-rooms-20261230';target.mkdir(parents=True,exist_ok=True)
        (target/'NATIVE-FAMILY-BROWSER.json').write_text(json.dumps({**result,'qaDirectory':str(directory)},indent=2),encoding='utf-8')
        print(json.dumps(result),flush=True)
    finally:
        if process and process.poll()is None:
            if docker:subprocess.run([docker,'stop','--timeout','5','5bmath-rooms-browser-qa-20261230'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
            else:process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        log.close()


if __name__=='__main__':main()
