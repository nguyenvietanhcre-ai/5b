'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../frontend/practice-session.js'),'utf8');
function setup(provider='main'){
 const events={},storage=new Map(),calls=[],state={account:{id:7},state:{studentId:8},csrf:'test'},exam={revision:4,index:0,answers:provider==='main'?{'q-a':'A'}:['A',''],questions:[{id:'q-a'},{id:'q-b'}],remainingMs:120000,runState:'paused'};
 let context='one',recovered=0,flushed=0,cursor=0,redrawn=0;
 const window={addEventListener:(name,fn)=>events[name]=fn},document={hidden:false,addEventListener:(name,fn)=>events[name]=fn};
 const sandbox={window,document,PlatformAPI:{snapshot:state,get familyContext(){return context;},request:async route=>{calls.push(route);return{runState:route.endsWith('/pause')?'paused':'running',remainingMs:119000};}},localStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},setInterval:()=>1,clearInterval:()=>{},location:{reload:()=>assert.fail('Draft recovery must not reload the page')},URL,Date,JSON,Number,Object,Array,Set};
 vm.runInNewContext(source,sandbox);
 const config={provider,id:provider==='main'?'22':'a'.repeat(32),exam,flush:async()=>{flushed++;},persistCursor:async()=>{cursor++;},recover:draft=>{recovered++;exam.answers=draft.answers;exam.index=draft.index;},onRecovered:()=>redrawn++};
 const key=()=>`5bmath-practice-draft:${JSON.stringify([state.account.id,state.state.studentId,context])}:${provider}:${config.id}`;
 return{session:window.PracticeSession,exam,events,calls,storage,key,config,setOwner:()=>{context='two';},counts:()=>({recovered,flushed,cursor,redrawn})};
}
for(const provider of ['main','school']){
 test(provider+': unchanged cache resumes without recovery or redraw',async()=>{const s=setup(provider);s.storage.set(s.key(),JSON.stringify({revision:4,index:0,answers:s.exam.answers}));await s.session.start(s.config);assert.equal(s.counts().recovered,0);assert.equal(s.counts().redrawn,0);assert.equal(s.calls.length,1);assert(!s.storage.has(s.key()));await s.session.start({...s.config});assert.equal(s.calls.length,1);});
 test(provider+': changed cache restores once in place and persists cursor',async()=>{const s=setup(provider),answers=provider==='main'?{'q-a':'B'}:['B',''];s.storage.set(s.key(),JSON.stringify({revision:4,index:1,answers}));await s.session.start(s.config);assert.deepEqual(JSON.parse(JSON.stringify(s.exam.answers)),answers);assert.equal(s.exam.index,1);assert.deepEqual(s.counts(),{recovered:1,flushed:1,cursor:1,redrawn:1});await s.session.start({...s.config});assert.equal(s.counts().recovered,1);});
 test(provider+': pause saves draft, flushes answers, persists position and pauses clock',async()=>{const s=setup(provider);await s.session.start(s.config);await s.session.pause();assert.equal(JSON.parse(s.storage.get(s.key())).index,0);assert(s.calls.at(-1).endsWith('/pause'));assert.equal(s.exam.runState,'paused');assert.equal(s.counts().cursor,1);});
}
test('invalid cursor is ignored; another profile cache is never restored',async()=>{const s=setup();s.storage.set(s.key(),JSON.stringify({revision:4,index:999,answers:{'q-a':'B'}}));await s.session.start(s.config);assert.equal(s.counts().recovered,0);s.session.finish();s.storage.set(s.key(),JSON.stringify({revision:4,index:1,answers:{'q-a':'B'}}));s.setOwner();await s.session.start(s.config);assert.equal(s.counts().recovered,0);});
test('pagehide retains a draft and sends pause without a navigation/reload',async()=>{const s=setup();await s.session.start(s.config);s.exam.index=1;s.events.pagehide();await new Promise(resolve=>setImmediate(resolve));assert.equal(JSON.parse(s.storage.get(s.key())).index,1);assert(s.calls.at(-1).endsWith('/pause'));assert.equal(s.exam.runState,'paused');});
