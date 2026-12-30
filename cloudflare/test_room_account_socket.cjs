// Actual loopback two-Worker account authorization; generated cookies only.
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [inputPath,outputPath]=process.argv.slice(2),input=JSON.parse(fs.readFileSync(inputPath,'utf8'));
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(input.origin));
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.platform==='win32'?{channel:'chrome'}:{})});
 try{
  const context=await browser.newContext();await context.addCookies(input.cookies);
  const page=await context.newPage();await page.goto(input.origin);
  await page.evaluate(async value=>{
   const encode=x=>btoa(x).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
   const socket=new WebSocket(location.origin.replace('http:','ws:')+'/api/v1/games/live?game=duel&room='+value.roomId,['5bmath-live','csrf.'+encode(value.csrf),'ctx.']);
   window.qaSocket=socket;window.qaMessages=[];window.qaClose=null;
   socket.addEventListener('message',e=>qaMessages.push(e.data));socket.addEventListener('close',e=>qaClose=e.code);
   await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=()=>reject(Error('Authenticated socket failed'));setTimeout(()=>reject(Error('Socket timeout')),10000);});
  },input);
  await page.waitForFunction(()=>qaMessages.includes('{"type":"changed"}'));
  await page.evaluate(()=>qaSocket.send('verify'));await page.waitForFunction(()=>qaMessages.includes('verified'));
  const denied=await page.evaluate(async value=>{
   const headers={'Content-Type':'application/json','X-CSRF-Token':value.csrf};
   const loggedOut=await fetch('/api/v1/auth/logout',{method:'POST',headers,body:'{}'});
   if(loggedOut.status!==200)throw Error('Synthetic logout failed');
   const response=await fetch('/api/v1/arena',{method:'POST',headers,body:JSON.stringify({action:'state',code:value.code,token:value.token})});
   qaSocket.send('verify');return response.status;
  },input);
  assert.equal(denied,401);await page.waitForFunction(()=>qaClose===1008);
  const report={passed:true,actualAccountUpgrade:true,actualBindingRoute:true,protectedReadDeniedImmediatelyAfterLogout:true,socketClosedOnVerification:true};
  fs.writeFileSync(outputPath,JSON.stringify(report,null,2));console.log(JSON.stringify(report));
 }finally{await browser.close();}
})().catch(error=>{console.error(error.message);process.exitCode=1;});
