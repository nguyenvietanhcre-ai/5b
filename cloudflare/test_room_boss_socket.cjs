// Actual loopback Worker + account auth; generated cookie fixture only.
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
(async()=>{
 const input=JSON.parse(fs.readFileSync(process.argv[2],'utf8')),output=process.argv[3];
 const browser=await chromium.launch({headless:true,...(process.platform==='win32'?{channel:'chrome'}:{})});
 const report={passed:false};
 try{
  const context=await browser.newContext();await context.addCookies(input.cookies);
  const page=await context.newPage();await page.goto(input.origin+'/api/health');
  const result=await page.evaluate(async data=>{
   const encode=s=>btoa(unescape(encodeURIComponent(s))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
   const url=new URL('/api/v1/games/live',data.origin);url.protocol='ws:';url.search=new URLSearchParams({game:'boss',room:data.answer.eventId});
   const socket=new WebSocket(url,['5bmath-live','csrf.'+encode(data.csrf),'ctx.']);
   const frames=[];socket.addEventListener('message',event=>{if(event.data!=='pong'&&event.data!=='verified')frames.push(JSON.parse(event.data));});
   await new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('Boss socket upgrade timed out')),15000);socket.onopen=()=>{clearTimeout(timer);resolve();};socket.onerror=()=>reject(Error('Boss socket upgrade failed'));});
   const response=await fetch('/api/v1/boss/answer',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':data.csrf},body:JSON.stringify(data.answer)});
   const answer=await response.json();
   const start=Date.now();while(!frames.some(v=>v.type==='boss-common'&&v.common.hp===99)&&Date.now()-start<10000)await new Promise(resolve=>setTimeout(resolve,50));
   socket.close();return {status:response.status,answer,frames};
  },input);
  assert.equal(result.status,200);assert.equal(result.answer.event.hp,99);
  const common=result.frames.find(v=>v.type==='boss-common'&&v.common.hp===99);assert(common,'Missing shared Boss push');
  assert.equal(common.common.gradeRank,1);assert.equal(common.common.leaderboardGrade,5);
  const forbidden=new Set(['sid','studentId','question','answer','token','claimId','rewardXp','requestKey','cookie','csrf']);
  function inspect(value){if(Array.isArray(value))return value.forEach(inspect);if(value&&typeof value==='object')for(const [key,item]of Object.entries(value)){assert(!forbidden.has(key),'Private field in WS: '+key);inspect(item);}}
  inspect(common);
  report.passed=true;report.actualBossUpgrade=true;report.publicSharedHpBoardAndOwnRank=true;report.privateFieldsAbsent=true;
 }finally{await browser.close();fs.writeFileSync(output,JSON.stringify(report,null,2));}
 console.log(JSON.stringify(report));
})().catch(error=>{console.error(error.stack);process.exitCode=1;});
