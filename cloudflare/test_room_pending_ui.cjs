// Real frontend modules + Chromium; synthetic API responses, never live data.
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),reportDir=process.argv[2];
assert(reportDir&&path.isAbsolute(reportDir));
const rid='a'.repeat(32),viewports=[{width:390,height:844},{width:844,height:390},{width:1440,height:900}];
const setup=`
window.qaPending=true;window.qaRoomReads=0;window.qaSessionReads=0;window.qaSaves=0;window.qaSessionUpdates=0;window.qaToasts=[];
window.qaTimerDelays=[];window.qaTimerFired=[];const qaOriginalTimeout=window.setTimeout;window.setTimeout=(fn,ms,...args)=>{qaTimerDelays.push(ms);return qaOriginalTimeout(()=>{qaTimerFired.push(ms);fn(...args);},ms);};
window.GamesArt={clearMotion(){}};window.GameSession={accept(){},setRoomView(){},conflict(){},liveReady(){return false;}};
const player={studentId:1,name:'Mầm thử nghiệm',mascot:'sprout',xp:0,seat:0,steps:5,correct:5,totalTimeMs:2000,lastStepAt:0,answered:true,forfeited:false,mine:true};
window.PlatformAPI={snapshot:{authenticated:true,account:{id:1},csrf:'synthetic'},familyContext:'synthetic',familyState:null,async request(route){
 if(route==='group-games/catalogue')return {ready:true,enabled:true};
 if(route==='session'){qaSessionReads++;return {authenticated:true,state:{points:3}};}
 qaRoomReads++;
 if(route==='boss/state')return {serverTime:Date.now(),sourceReady:true,current:{id:'2026-12-30-toi',boss:'Rồng Mây Con',opens_at:Date.now()/1000-1800,closes_at:Date.now()/1000-1},next:{id:'2026-12-31-toi',boss:'Bạn Boss',opens_at:Date.now()/1000+86400,closes_at:Date.now()/1000+88200},previousBoard:null,recent:null,event:{id:'2026-12-30-toi',boss:'Rồng Mây Con',status:'expired',hp:99,maxHp:100,question:null,joined:false,participated:true,grade:5,leaderboardGrade:5,leaderboard:[],players:[],contribution:1,rewardXp:qaPending?0:4,settlementPending:qaPending}};
 if(route==='arena')return {status:'finished',settlementPending:qaPending,gameClaim:null,result:{id:'${rid}',grade:5,mode:'player',outcome:'win',correct:20,rounds:20,points:qaPending?0:2,xpBefore:0,xpAfter:qaPending?0:2,completed:true,review:[],settlementPending:qaPending}};
 return {room:{id:'${rid}',code:'ABC12345',mode:'capture_flag',grade:5,status:'finished',createdAt:0,mapIndex:0,round:5,target:5,winnerId:1,endReason:'target_reached',playMode:'human',players:[player],rankings:[{studentId:1,rank:1,points:qaPending?0:3,correct:5,totalTimeMs:2000}],serverTime:Date.now(),settlementPending:qaPending}};
}};
`;
const arenaSetup=`
sessionStorage.setItem('5bmath-room',JSON.stringify({code:'ABC123',token:'synthetic'}));
window.qaContext={live:true,browser:true,currentRoute:'room',polling:false,currentBattle:null,state:{points:0,battles:{}},
 host:{toast(message){qaToasts.push(message);}},setMobileMenu(){},receiveArenaDiscipline(){},updateArenaDiscipline(){},mascotVisuals:{pendingUntil(){return 0;}},
 load(){},queuePromotion(){},save(){qaSaves++;},go(route){this.currentRoute=route;},
 escape:x=>String(x),octopusFinaleUntil:0,owlFinaleUntil:0,catFinaleUntil:0};
window.qaArena=LearningFeatures.arena.create(qaContext);window.qaReady=qaArena.pollRoom(true);
window.qaParentPoll=setInterval(()=>qaArena.pollRoom(false),1000);
`;
const server=http.createServer((req,res)=>{
 const url=new URL(req.url,'http://127.0.0.1');
 const files={'/styles.css':'frontend/styles.css','/learning.css':'frontend/learning.css','/group-games.css':'frontend/group-games.css','/group-games.js':'frontend/group-games.js','/arena.js':'frontend/learning-modules/arena.js'};
 if(url.pathname.startsWith('/arena-art/')&&url.pathname.endsWith('.webp')){const target=path.resolve(root,'frontend','.'+url.pathname),allowed=path.resolve(root,'frontend/arena-art');if(target.startsWith(allowed+path.sep)&&fs.existsSync(target)&&fs.statSync(target).isFile()){res.setHeader('Content-Type','image/webp');res.end(fs.readFileSync(target));return;}}
 if(files[url.pathname]){res.setHeader('Content-Type',url.pathname.endsWith('.css')?'text/css':'text/javascript');res.end(fs.readFileSync(path.join(root,files[url.pathname])));return;}
 if(url.pathname==='/duel/'||url.pathname==='/dau-tri/'){
  const arena=url.pathname==='/duel/';res.setHeader('Content-Type','text/html; charset=utf-8');
  res.end('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/learning.css"><link rel="stylesheet" href="/group-games.css"><body class="learning-mode"><main class="card card-pad" style="max-width:1100px;margin:12px auto">'+(arena?'<h1>Đấu trí</h1>':'<section id="group-games"></section>')+'</main><script>'+setup+'</script><script src="'+(arena?'/arena.js':'/group-games.js')+'"></script><script>'+(arena?arenaSetup:'window.qaReady=FivePlayerGames.mount("arena",()=>qaSessionUpdates++);')+'</script>');return;
 }
 res.statusCode=404;res.end('Not found');
});
(async()=>{
 await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(19965,'127.0.0.1',resolve);});
 const browser=await chromium.launch({headless:true,...(process.platform==='win32'?{channel:'chrome'}:{})});
 const report={passed:false,scope:'Actual Chromium/frontend modules; synthetic API/UI fixture only',checks:[]};
 try{
  for(const mode of ['duel','group','boss'])for(const viewport of viewports){
   const page=await browser.newPage({viewport});const errors=[];page.on('pageerror',e=>errors.push(e.message));
   await page.clock.install();
   await page.goto('http://127.0.0.1:19965/'+(mode==='duel'?'duel/':mode==='boss'?'dau-tri/?game=boss':'dau-tri/?game=capture_flag&room='+rid));
   await page.evaluate(()=>qaReady);
   assert((await page.locator('body').innerText()).includes('Đang xác nhận kết quả'));
   assert.equal(await page.evaluate(()=>qaSaves+qaSessionUpdates+qaSessionReads),0,'Pending reward reached account/session state');
   assert.equal(await page.locator('.group-results-table').count(),0);
   for(const delay of [1000,2000,4000,8000,15000,30000]){await page.clock.runFor(delay);await page.evaluate(()=>Promise.resolve());}
   assert.equal(await page.evaluate(()=>qaRoomReads),7,'Retry budget diagnostic: '+JSON.stringify({errors,state:await page.evaluate(()=>({reads:qaRoomReads,hidden:document.hidden,profile:PlatformAPI.familyContext,csrf:PlatformAPI.snapshot.csrf,credentials:!!sessionStorage.getItem('5bmath-room'),delays:qaTimerDelays,fired:qaTimerFired,toasts:qaToasts}))}));
   await page.clock.runFor(120000);assert.equal(await page.evaluate(()=>qaRoomReads),7,'A periodic poll bypassed the pending retry budget');
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2);assert.equal(overflow,false,'Pending UI overflows the viewport');
   const screenshot=path.join(reportDir,'pending-'+mode+'-'+viewport.width+'x'+viewport.height+'.png');await page.screenshot({path:screenshot,fullPage:true});
   await page.evaluate(()=>{qaPending=false;});
   await page.locator(mode==='duel'?'[data-room-settlement-retry]':mode==='boss'?'[data-boss-settlement-retry]':'[data-group-action="settlement-retry"]').click();
   await page.evaluate(()=>Promise.resolve());
   if(mode==='duel')assert.equal(await page.evaluate(()=>qaContext.state.points),2);
   else{assert.equal(await page.evaluate(()=>qaSessionUpdates),1);assert((await page.locator('body').innerText()).includes(mode==='boss'?'4 XP':'3 XP'));}
   assert.equal(errors.length,0,errors.join('; '));
   report.checks.push({mode,...viewport,boundedRetries:true,noPrematureReward:true,acknowledgedReward:true,overflow:false,screenshot});
   await page.close();
  }
  const page=await browser.newPage();await page.clock.install();await page.goto('http://127.0.0.1:19965/duel/');await page.evaluate(()=>qaReady);
  await page.evaluate(()=>{PlatformAPI.familyContext='changed-profile';PlatformAPI.snapshot.csrf='changed-csrf';});await page.clock.runFor(60000);
  assert.equal(await page.evaluate(()=>qaRoomReads),1,'Retry crossed a profile change');await page.close();
  report.profileChangeStopsRetry=true;report.passed=true;
 }finally{await browser.close();await new Promise(resolve=>server.close(resolve));fs.writeFileSync(path.join(reportDir,'PENDING-UI.json'),JSON.stringify(report,null,2));}
 console.log(JSON.stringify({passed:report.passed,layouts:report.checks.length,profileChangeStopsRetry:report.profileChangeStopsRetry}));
})().catch(error=>{console.error(error.stack);server.close();process.exitCode=1;});
