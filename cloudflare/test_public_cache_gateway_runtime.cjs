// Real local Cache API + real local Python/SQLite DO. Synthetic principals only.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {Miniflare,convertV4MiniflareOptions}=require('miniflare');
const [origin,reportPath]=process.argv.slice(2),root=path.resolve(__dirname,'..');
const operator=process.env.FIVEBMATH_QA_OPERATOR,admin=JSON.parse(process.env.FIVEBMATH_QA_ADMIN);
let cookie='',csrf='';const workers=[];
async function direct(route,{body,ops=false}={}){
 const headers={Origin:origin,...(ops?{Authorization:'Bearer '+operator}:cookie?{Cookie:cookie}:{}),...(body?{'Content-Type':'application/json','X-CSRF-Token':csrf}:{})};
 const response=await fetch(origin+route,{method:body?'POST':'GET',headers,body:body?JSON.stringify(body):undefined});
 if(!ops&&response.headers.getSetCookie().length)cookie=response.headers.getSetCookie().map(item=>item.split(';')[0]).join('; ');
 const text=await response.text();assert.equal(response.status,200,route+' '+response.status+' '+text.slice(0,120));
 const data=JSON.parse(text);if(data.csrf)csrf=data.csrf;return data;
}
const readCount=snapshot=>Object.entries(snapshot.series).filter(([key])=>key.startsWith('http.')).reduce((sum,[,value])=>sum+(value.rowsRead||0),0);
(async()=>{
 const source=fs.readFileSync(path.join(root,'scripts/pages-worker.mjs'),'utf8')
  .replace('const liveBackend = false; // BUILD_LIVE_BACKEND','const liveBackend = true; // BUILD_LIVE_BACKEND')
  .replace('new Set([]); // BUILD_PUBLIC_PAGE_PATHS',"new Set(['/','/dang-ky-kiem-tra-dau-vao/','/bai-hoc-toan-lop-5/','/sitemap.xml','/robots.txt']); // BUILD_PUBLIC_PAGE_PATHS")
  .replace("const publicCacheBuild = ''; // BUILD_PUBLIC_CACHE_VERSION","const publicCacheBuild = 'actual-workerd-qa'; // BUILD_PUBLIC_CACHE_VERSION");
 let backendReads=0,controlCalls=0;
 for(let i=0;i<2;i++){
  const options={port:19956+i,workers:[{name:'public-gateway-'+i,modules:true,script:source,compatibilityDate:'2026-11-12',
   serviceBindings:{BACKEND:async request=>{
    const url=new URL(request.url);if(url.pathname==='/api/public-cache/state')controlCalls++;else backendReads++;
    return fetch(new Request(new URL(url.pathname+url.search,origin),request));
   },ASSETS:async request=>new Response('<h1>Public course catalogue</h1>',{status:new URL(request.url).pathname==='/unknown/'?404:200,headers:{'Content-Type':'text/html'}})}}]};
  const worker=new Miniflare(convertV4MiniflareOptions?convertV4MiniflareOptions(options):options);
  workers.push(worker);await worker.ready;
 }
 const gateway=(index,route,headers={})=>workers[index].dispatchFetch('https://5bmath.vn'+route,{headers,redirect:'manual'});
 await direct('/api/staff/site-visibility/login',{body:admin});
 await direct('/api/public-cache/state');
 const original=(await direct('/api/staff/site-visibility')).visibility;
 assert.equal(original.hidden,false);
 const epochBefore=(await direct('/api/public-cache/state')).version;
 const denied=await fetch(origin+'/api/staff/public-cache/invalidate',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},body:'{}'});
 assert.equal(denied.status,401);await denied.text();
 const badCsrf=await fetch(origin+'/api/staff/public-cache/invalidate',{method:'POST',headers:{Origin:origin,Cookie:cookie,'Content-Type':'application/json','X-CSRF-Token':'wrong-qa-value'},body:'{}'});
 assert.equal(badCsrf.status,403);await badCsrf.text();
 assert.equal((await direct('/api/public-cache/state')).version,epochBefore);
 // Equivalent old gateway work: document visibility RPC + one public API RPC.
 const before=await direct('/__ops/sql-metrics',{ops:true});
 for(let i=0;i<20;i++){
  const probe=await fetch(origin+'/api/site-visibility/check');assert.equal(probe.status,204);
  assert.equal((await fetch(origin+'/api/website/legal')).status,200);
 }
 const after=await direct('/__ops/sql-metrics',{ops:true});
 const beforeRows=readCount(after)-readCount(before);assert(beforeRows>0);
 const miss=await gateway(0,'/api/website/legal');assert.equal(miss.headers.get('CF-Cache-Status'),'MISS');await miss.text();
 const otherMiss=await gateway(1,'/api/website/legal');assert.equal(otherMiss.headers.get('CF-Cache-Status'),'MISS');await otherMiss.text();
 const page=await gateway(0,'/bai-hoc-toan-lop-5/');assert.equal(page.status,200);await page.text();
 const warmBefore=await direct('/__ops/sql-metrics',{ops:true}),originBefore=backendReads;
 for(let i=0;i<20;i++){
  const a=await gateway(0,'/bai-hoc-toan-lop-5/'),b=await gateway(i%2,'/api/website/legal');
  assert.equal(a.headers.get('CF-Cache-Status'),'HIT');assert.equal(b.headers.get('CF-Cache-Status'),'HIT');
  await a.text();await b.text();
 }
 const warmAfter=await direct('/__ops/sql-metrics',{ops:true});
 const afterRows=readCount(warmAfter)-readCount(warmBefore);
 assert.equal(afterRows,0,'Warm public cache produced HTTP SQL reads');assert.equal(backendReads,originBefore);
 const warmContentCalls=backendReads-originBefore;
 const gateBefore=await direct('/__ops/sql-metrics',{ops:true});
 for(const [route,status] of [['/tai-khoan/',200],['/unknown/',404],['/dang-ky-kiem-tra-dau-vao',308]]){
  const response=await gateway(0,route);assert.equal(response.status,status);await response.text();
 }
 const gateAfter=await direct('/__ops/sql-metrics',{ops:true});
 assert.equal(readCount(gateAfter)-readCount(gateBefore),0,'Uncached static/redirect gate touched SQL');
 const privateResponse=await gateway(0,'/api/website/legal',{Cookie:'qa-canary=private'});
 assert.equal(privateResponse.headers.get('CF-Cache-Status'),null);assert.equal(privateResponse.headers.get('Cache-Control'),'no-store');await privateResponse.text();
 await direct('/api/staff/public-cache/invalidate',{body:{}});
 for(let index=0;index<2;index++){
  const response=await gateway(index,'/api/website/legal');assert.equal(response.headers.get('CF-Cache-Status'),'MISS');await response.text();
 }
 await direct('/api/staff/site-visibility',{body:{hidden:true,revision:original.revision}});
 for(let index=0;index<2;index++){
  const response=await gateway(index,'/api/website/legal');assert.equal(response.status,503);assert.equal(response.headers.get('Cache-Control'),'no-store');await response.text();
 }
 const hidden=(await direct('/api/staff/site-visibility')).visibility;
 await direct('/api/staff/site-visibility',{body:{hidden:false,revision:hidden.revision}});
 const reopened=await gateway(1,'/api/website/legal');assert.equal(reopened.status,200);assert.equal(reopened.headers.get('CF-Cache-Status'),'MISS');await reopened.text();
 const result={passed:true,scope:'Real local Cache API + actual Python workerd SQLite; synthetic data only',
  requestsPerArm:40,uncachedHttpRowsRead:beforeRows,warmHttpRowsRead:afterRows,
  warmOriginContentCalls:warmContentCalls,controlCalls,
  independentCaches:2,invalidationAcrossCaches:true,maintenanceBlockedWarmCache:true,privateBypass:true,uncachedStaticGateSqlFree:true,
  metricsBefore:before,metricsUncachedAfter:after,metricsWarmBefore:warmBefore,metricsWarmAfter:warmAfter};
 fs.writeFileSync(reportPath,JSON.stringify(result,null,2));console.log(JSON.stringify({...result,metricsBefore:undefined,metricsUncachedAfter:undefined,metricsWarmBefore:undefined,metricsWarmAfter:undefined}));
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(async()=>{await Promise.allSettled(workers.map(worker=>worker.dispose()));});
