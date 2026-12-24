'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../frontend/practice-ai.js'),'utf8'),flush=()=>new Promise(resolve=>setImmediate(resolve));
function fixture(assessment={jobs:[{id:'a'.repeat(32),state:'running'}],statusPath:'practice-ai/jobs/'+'a'.repeat(32)+'/status',statusVersion:'v1'}){
 const timers=[],requests=[],note={textContent:''},root={isConnected:true,querySelector:selector=>selector==='[data-ai-message]'?note:null,querySelectorAll:()=>[]};let reloads=0,response=()=>({version:'v1',pending:true,queuedJobId:null});
 const window={addEventListener:()=>{}},document={hidden:false,activeElement:null,dispatchEvent:()=>{},addEventListener:()=>{}},PlatformAPI={snapshot:{account:{id:1},csrf:'csrf'},familyContext:'child-1',async request(route,body,options){requests.push({route,body,options});return response(route,body);}};
 const context={window,document,PlatformAPI,URL:{revokeObjectURL:()=>{}},setTimeout(fn,delay){const t={fn,delay};timers.push(t);return t;},clearTimeout(t){if(t)t.cancelled=true;},console};vm.createContext(context);vm.runInContext(source,context);
 const bind=(callback=async()=>{reloads++;})=>window.PracticeAI.bind(root,{aiAssessment:assessment},callback);bind();
 return{window,document,PlatformAPI,root,note,timers,requests,bind,response(fn){response=fn;},get reloads(){return reloads;},async tick(){const t=timers.find(t=>!t.cancelled&&!t.fired);assert(t,'No scheduled poll');t.fired=true;await t.fn();await flush();return t.delay;}};
}
(async()=>{
 let cases=0;
 const idle=fixture();for(let i=0;i<5;i++)await idle.tick();assert.equal(idle.requests.length,5);assert.equal(idle.reloads,0);assert.equal(idle.requests[0].body,undefined);cases++;
 const changed=fixture();changed.response(()=>({version:'v2',pending:false,queuedJobId:null}));await changed.tick();assert.equal(changed.reloads,1);assert.equal(changed.requests.length,1);cases++;
 const queued=fixture({jobs:[{id:'a'.repeat(32),state:'queued'}],statusPath:'status',statusVersion:'v1'});let processed=false;queued.response(route=>{if(route.endsWith('/process')){processed=true;return{job:{state:'done'}};}return{version:processed?'v2':'v1',pending:!processed,queuedJobId:processed?null:'a'.repeat(32)};});await queued.tick();assert.equal(queued.requests.length,3);assert.equal(queued.requests.filter(r=>r.route.endsWith('/process')).length,1);assert.equal(queued.reloads,1);cases++;
 const alreadyRunning=fixture({jobs:[{id:'a'.repeat(32),state:'queued'}],statusPath:'status',statusVersion:'v1'});alreadyRunning.response(()=>({version:'running-v2',pending:true,queuedJobId:null}));await alreadyRunning.tick();assert.equal(alreadyRunning.requests.length,1);assert.equal(alreadyRunning.reloads,1);cases++;
 const legacy=fixture({jobs:[{id:'a'.repeat(32),state:'running'}]});await legacy.tick();assert.equal(legacy.requests.length,0);assert.equal(legacy.reloads,1);cases++;
 const rollback=fixture();rollback.response(()=>{const e=Error('Not found');e.status=404;throw e;});await rollback.tick();assert.equal(rollback.reloads,1);cases++;
 const hidden=fixture();hidden.document.hidden=true;await hidden.tick();assert.equal(hidden.requests.length,0);assert.equal(hidden.timers.length,1);assert(hidden.timers.every(t=>t.fired||t.cancelled),'Hidden pending job schedules no replacement timer');cases++;
 const editing=fixture();editing.document.activeElement={matches:()=>true};await editing.tick();assert.equal(editing.requests.length,0);cases++;
 const denied=fixture();denied.response(()=>{const e=Error('Revoked');e.status=403;throw e;});await denied.tick();assert.equal(denied.reloads,0);assert(denied.note.textContent.includes('bài đã lưu'));cases++;
 const profile=fixture();let resolve;profile.response(()=>new Promise(done=>resolve=done));const poll=profile.tick();await flush();profile.PlatformAPI.familyContext='child-2';resolve({version:'v2'});await poll;assert.equal(profile.reloads,0);cases++;
 const closed=fixture();let finish;closed.response(()=>new Promise(done=>finish=done));const pending=closed.tick();await flush();closed.window.PracticeAI.stop();finish({version:'v2'});await pending;assert.equal(closed.reloads,0);cases++;
 const prepare=fixture({jobs:[],preparePath:'practice-ai/school/'+'b'.repeat(32)+'/prepare'});await prepare.tick();assert.equal(prepare.requests.length,1);assert.equal(prepare.requests[0].body&&Object.keys(prepare.requests[0].body).length,0);assert.equal(prepare.reloads,1);cases++;
 const done=fixture({jobs:[{state:'done',id:'a'.repeat(32)}]});assert.equal(done.timers.length,0);cases++;
 // Rebinding during a reload creates a new timer. The older finally must not
 // clear another generation's in-flight guard or create a duplicate timer.
 const rebound=fixture();let releaseOld;rebound.response(()=>new Promise(done=>releaseOld=done));const old=rebound.tick();await flush();rebound.bind();let releaseNew;rebound.response(()=>new Promise(done=>releaseNew=done));const newer=rebound.tick();await flush();releaseOld({version:'v2'});await old;assert.equal(rebound.requests.length,2);releaseNew({version:'v1',queuedJobId:null});await newer;assert.equal(rebound.reloads,0);cases++;
 console.log(JSON.stringify({passed:true,cases,syntheticOnly:true,realNetwork:false,paidCalls:0,unchangedRunningReloads:idle.reloads,unchangedStatusRequests:idle.requests.length}));
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
