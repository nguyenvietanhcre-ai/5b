// Only talks to the generated loopback QA worker. No real user or cloud login.
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [origin,reportPath]=process.argv.slice(2);
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
const key='qa:duel:'+'a'.repeat(32);
async function stats(){const r=await fetch(origin+'/qa/stats',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key,request:{}})});assert.equal(r.status,200);return r.json();}
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.platform==='win32'?{channel:'chrome'}:{})});
 try{
  const page=await browser.newPage();await page.goto(origin);
  const initial=await stats();
  const opened=await page.evaluate(async()=>{
   const encode=value=>btoa(value).replace(/=/g,'');
   const socket=new WebSocket(location.origin.replace('http:','ws:')+'/api/v1/games/live?game=duel&room='+'a'.repeat(32),['5bmath-live','csrf.'+encode('synthetic-csrf'),'ctx.'+encode('synthetic-context')]);
   window.qaSocket=socket;window.qaMessages=[];window.qaClosed=0;
   socket.addEventListener('message',event=>qaMessages.push(event.data));socket.addEventListener('close',()=>qaClosed++);
   return await new Promise((resolve,reject)=>{socket.onopen=()=>resolve(true);socket.onerror=()=>reject(Error('Synthetic WebSocket upgrade failed'));setTimeout(()=>reject(Error('Synthetic socket timeout')),10000);});
  });
  assert(opened);await page.waitForFunction(()=>qaMessages.includes('{"type":"changed"}'));
  // Let Workerd evict the idle object while preserving its socket attachment.
  await new Promise(resolve=>setTimeout(resolve,15000));
  const awake=await stats();
  assert(awake.constructors>initial.constructors,'Idle Room DO did not reconstruct; Hibernation not proven');
  assert.equal(awake.sockets,1);
  await page.evaluate(()=>qaSocket.send('verify'));
  await page.waitForFunction(()=>qaMessages.includes('verified'));
  const result=await page.evaluate(()=>({closed:qaClosed,readyState:qaSocket.readyState,messages:qaMessages}));
  assert.equal(result.closed,0);assert.equal(result.readyState,1);
  await page.evaluate(()=>qaSocket.close(1000,'QA complete'));
  const report={passed:true,scope:'Synthetic loopback actual Workerd Hibernation',constructorsBefore:initial.constructors,constructorsAfter:awake.constructors,socketPreserved:true,attachmentReauthorized:true};
  fs.writeFileSync(reportPath,JSON.stringify(report,null,2));console.log(JSON.stringify(report));
 }finally{await browser.close();}
})().catch(error=>{console.error(error.message);process.exitCode=1;});
