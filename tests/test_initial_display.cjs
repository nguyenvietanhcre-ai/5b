const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const events=new Map(),calls=[];
const family={authenticated:true,csrf:'csrf-a',context:'child-a',scope:'child',activeProfile:{type:'child'},selectedChildId:7};
const envelope=()=>({family,config:{},snapshot:{authenticated:true,csrf:'csrf-a',account:{id:7},state:{exams:{}}},initialReads:{'member-entitlements':{balances:{mascot:{remaining:4}}}}});
const sandbox={URLSearchParams,AbortSignal,AbortController,DOMException,structuredClone,Response,setTimeout,clearTimeout,setInterval:()=>0,BroadcastChannel:undefined,
  location:{pathname:'/tai-khoan/',search:'',replace:()=>{},reload:()=>{}},
  addEventListener:(event,fn)=>{if(!events.has(event))events.set(event,[]);events.get(event).push(fn);},
  document:{documentElement:{dataset:{backend:'database',page:'learn-profile'},classList:{toggle:()=>{}}},addEventListener:()=>{},querySelector:()=>null},
  fetch:async(url,options)=>{calls.push([url,options?.method||'GET']);return Response.json(url.startsWith('/api/v1/page-bootstrap')?envelope():{live:true});}};
sandbox.window={FamilyProfiles:{init:async()=>family,refresh:async()=>family},};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frontend/platform-api.js'),'utf8')+';globalThis.API=PlatformAPI;',sandbox);
(async()=>{
  const api=sandbox.API;
  await api.bootstrapPage('profile');const before=calls.length;
  const a=await api.request('member-entitlements');a.balances.mascot.remaining=999;
  const b=await api.request('member-entitlements');assert.equal(b.balances.mascot.remaining,4);assert.equal(calls.length,before,'same-paint panels must share the server display');
  await new Promise(r=>setTimeout(r,5));await api.request('member-entitlements');assert.equal(calls.length,before+1,'later events must read the server');
  await api.bootstrapPage('profile');await api.request('heartbeat',{});assert.equal(api.takeInitialRead('member-entitlements').balances.mascot.remaining,4);
  await api.bootstrapPage('profile');await api.request('preferences',{theme:'clay-sprout'});assert.equal(api.takeInitialRead('member-entitlements'),null,'business writes invalidate the display');
  await api.bootstrapPage('profile');await assert.rejects(()=>api.request('member-entitlements',undefined,{owner:999}),e=>e.name==='AbortError');
  let resolve;sandbox.fetch=()=>new Promise(r=>{resolve=r;});const pending=api.bootstrapPage('profile');
  for(const callback of events.get('family-profile-changed'))callback({});resolve(Response.json(envelope()));
  await assert.rejects(()=>pending,e=>e.name==='AbortError');assert.equal(api.snapshot.authenticated,false);assert.equal(api.takeInitialRead('member-entitlements'),null);
  console.log('Initial display: paint deduplication, later reads, balance isolation, mutation invalidation and late-profile response PASS');
})().catch(e=>{console.error(e);process.exitCode=1;});
