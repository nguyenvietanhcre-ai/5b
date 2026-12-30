const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
(async()=>{
 const fixture=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));assert.equal(fixture.origin,'http://127.0.0.1:19866');
 const browser=await chromium.launch({headless:true,...(process.platform==='win32'?{channel:'chrome'}:{})});
 const report={passed:false,scope:'Actual ASGI/frontend, generated families and questions only',checks:[]};
 try{
  const clients=[];
  for(const family of fixture.families){
   const context=await browser.newContext();await context.route('**/*',route=>new URL(route.request().url()).origin===fixture.origin?route.continue():route.abort());
   const client={context,csrf:'',familyContext:'',family};
   client.call=async(endpoint,body,expected=200)=>{
    const response=await context.request.fetch(fixture.origin+endpoint,{method:body===undefined?'GET':'POST',data:body,headers:{Origin:fixture.origin,'X-CSRF-Token':client.csrf,'X-Family-Context':client.familyContext}});
    assert.equal(response.status(),expected,endpoint+' '+(await response.text()).slice(0,240));const value=await response.json();
    if(value.csrf)client.csrf=value.csrf;if(value.context)client.familyContext=value.context;return value;
   };
   await client.call('/api/family/login',{email:family.email,password:family.password});
   await client.call('/api/family/select',{childId:family.childId});
   clients.push(client);
  }
  const [host,guest]=clients;
  const first=await host.call('/api/v1/arena',{action:'create',requestKey:'synthetic-browser-create'});
  const second=await guest.call('/api/v1/arena',{action:'join',code:first.code,requestKey:'synthetic-browser-join'});
  await host.call('/api/v1/arena',{action:'accept',code:first.code,token:first.token});
  const errors=[];
  for(const [index,client]of clients.entries()){
   const credentials=index?second:first;
   await client.context.addInitScript(value=>sessionStorage.setItem('5bmath-room',JSON.stringify(value)),{code:credentials.code,token:credentials.token});
   client.page=await client.context.newPage();client.page.on('pageerror',error=>errors.push(error.message));
   await client.page.goto(fixture.origin+'/phong-dau/');
  }
  await new Promise(resolve=>setTimeout(resolve,3500));
  const state=await host.call('/api/v1/arena',{action:'state',code:first.code,token:first.token});assert.equal(state.status,'playing');
  assert(!Object.hasOwn(state.battle.questions[0],'answer'));
  const answered=await host.call('/api/v1/arena',{action:'answer',code:first.code,token:first.token,index:0,answer:'wrong'});assert.equal(answered.battle.answer,'wrong');
  const previous={csrf:host.csrf,context:host.familyContext};
  await host.call('/api/family/parent/unlock',{password:host.family.password});
  const denied=await host.context.request.post(fixture.origin+'/api/v1/arena',{data:{action:'state',code:first.code,token:first.token},headers:{Origin:fixture.origin,'X-CSRF-Token':previous.csrf,'X-Family-Context':previous.context}});
  assert([401,403,409].includes(denied.status()),'Parent switch did not fence stale child');
  await host.call('/api/family/select',{childId:host.family.childId});
  const resumed=await host.call('/api/v1/arena',{action:'state',code:first.code,token:first.token});assert.equal(resumed.battle.answer,'wrong');
  await host.page.reload();
  for(const viewport of [{width:390,height:844},{width:844,height:390},{width:1440,height:900}]){
   await host.page.setViewportSize(viewport);await host.page.waitForTimeout(300);
   assert.equal(await host.page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false,'Native game overflows');
   assert((await host.page.locator('body').innerText()).trim().length>50);
   await host.page.screenshot({path:path.join(fixture.directory,'native-family-'+viewport.width+'x'+viewport.height+'.png'),fullPage:true});
   report.checks.push({...viewport,overflow:false});
  }
  await guest.call('/api/v1/game-claim',{action:'leave',claimId:second.gameClaim.claimId});
  const final=await host.call('/api/v1/arena',{action:'state',code:first.code,token:first.token});
  assert.equal(final.status,'finished');assert.equal(final.settlementPending,false);assert.equal(final.result.points,0);assert.equal(final.gameClaim,null);
  assert.equal(errors.length,0,errors.join('; '));
  report.passed=true;report.familyCookieAndContext=true;report.parentSwitchFencesStaleChild=true;report.childResumesSameAnswer=true;report.nativeRoomAndMainSettlement=true;report.javascriptErrors=errors;
 }finally{await browser.close();fs.writeFileSync(path.join(fixture.directory,'REPORT.json'),JSON.stringify(report,null,2));}
 console.log(JSON.stringify(report));
})().catch(error=>{console.error(error.stack);process.exitCode=1;});
