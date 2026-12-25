'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const raw=fs.readFileSync('scripts/pages-worker.mjs','utf8');
 const source=raw.replace('const liveBackend = false; // BUILD_LIVE_BACKEND','const liveBackend = true; // BUILD_LIVE_BACKEND')
 .replace('new Set([]); // BUILD_PUBLIC_PAGE_PATHS',"new Set(['/','/bai-hoc-toan-lop-5/','/dang-ky-kiem-tra-dau-vao/','/robots.txt','/sitemap.xml']); // BUILD_PUBLIC_PAGE_PATHS")
 .replace("const publicCacheBuild = ''; // BUILD_PUBLIC_CACHE_VERSION","const publicCacheBuild = 'qa-build'; // BUILD_PUBLIC_CACHE_VERSION");
 const worker=(await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'))).default;
 const entries=new Map(), stored=[],encodings=[];let epoch='a'.repeat(40),hidden=false,version=1,reads=0,controls=0,assets=0,mode='ok';
 globalThis.caches={default:{async match(key){return entries.get(key.url)?.clone();},async put(key,response){stored.push(key.url);entries.set(key.url,response.clone());}}};
 const maintenance=()=>new Response('maintenance',{status:503,headers:{'X-5BMath-Maintenance':'1','Cache-Control':'no-store'}});
 const env={BACKEND:{fetch:async request=>{
  const u=new URL(request.url);
  if(u.pathname==='/api/public-cache/state'){controls++;return hidden?maintenance():Response.json({version:epoch});}
  if(u.pathname==='/api/site-visibility/check')return hidden?maintenance():new Response(null,{status:204});
  if(hidden&&!u.pathname.startsWith('/api/staff/'))return maintenance();
  if(u.pathname==='/api/staff/public-cache/invalidate'){epoch='b'.repeat(40);return Response.json({invalidated:true});}
  reads++;
  if(u.pathname!=='/api/website/legal')return Response.json({private:'unique-owner'},{status:401,headers:{'Cache-Control':'no-store'}});
  encodings.push(request.headers.get('Accept-Encoding'));
  if(mode==='status')return Response.json({error:'unavailable'},{status:503,headers:{'Cache-Control':'no-store'}});
  const headers={'Cache-Control':'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400','X-5BMath-Public-Cache':'1'};
  if(request.headers.has('Cookie')||request.headers.has('Authorization')){delete headers['X-5BMath-Public-Cache'];headers['Cache-Control']='no-store';}
  if(mode==='cookie')headers['Set-Cookie']='private=canary';
  if(mode==='unreviewed')delete headers['X-5BMath-Public-Cache'];
  return Response.json({version},{headers});
 }},ASSETS:{fetch:async request=>{assets++;return new Response('<h1>Public '+new URL(request.url).pathname+'</h1>',{headers:{'Content-Type':'text/html'}});}}};
 const pending=[],ctx={waitUntil(work){pending.push(work);}};
 const get=(path='/api/website/legal',init={})=>worker.fetch(new Request('https://5bmath.vn'+path,init),env,ctx);
 let response=await get('/api/website/legal',{headers:{'Accept-Encoding':'gzip, br'}});assert.equal(response.status,200);assert.equal(response.headers.get('CF-Cache-Status'),'MISS');assert.equal((await response.json()).version,1);assert.equal(encodings[0],'identity');
 const baseline=reads;
 for(let i=0;i<100;i++){response=await get();assert.equal(response.headers.get('CF-Cache-Status'),'HIT');assert.equal(response.headers.get('Age'),'0');}
 assert.equal(reads,baseline);assert.equal(controls,101);
 assert.match(response.headers.get('Cache-Control'),/s-maxage=3600, stale-while-revalidate=86400/);
 for(const headers of [{Cookie:'family=secret'},{Authorization:'Bearer private'},{'X-Family-Context':'child'},{Range:'bytes=0-2'}]){
  const old=controls;response=await get('/api/website/legal',{headers});assert.equal(response.status,200);assert.equal(response.headers.get('CF-Cache-Status'),null);assert.equal(controls,old);
 }
 for(const path of ['/api/v1/page-bootstrap?view=plans','/api/family/state','/api/v1/member-entitlements','/api/v1/school-exams?view=options','/api/v1/practice-ai/jobs/one','/api/website/legal?unknown=one']){
  const old=controls;response=await get(path);assert.equal(response.headers.get('CF-Cache-Status'),null);assert.equal(controls,old);
 }
 const before=reads;response=await get('/api/website/legal',{method:'HEAD'});assert.equal(await response.text(),'');assert.equal(response.headers.get('CF-Cache-Status'),'HIT');assert.equal(reads,before);
 version=2;await get('/api/staff/public-cache/invalidate',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
 response=await get();assert.equal(response.headers.get('CF-Cache-Status'),'MISS');assert.equal((await response.json()).version,2);
 response=await get();assert.equal(response.headers.get('CF-Cache-Status'),'HIT');
 hidden=true;const beforeHidden=reads;response=await get();assert.equal(response.status,503);assert.equal(reads,beforeHidden);hidden=false;
 // A new DO owner/global epoch cannot reach a cached response from an old owner.
 epoch='c'.repeat(40);response=await get();assert.equal(response.headers.get('CF-Cache-Status'),'MISS');
 for(const bad of ['status','cookie','unreviewed']){
  epoch=(bad==='status'?'d':bad==='cookie'?'e':'f').repeat(40);mode=bad;const count=stored.length;
  await get();await get();assert.equal(stored.length,count);
 }
 mode='ok';epoch='1'.repeat(40);const beforeConcurrent=reads;
 await Promise.all(Array.from({length:20},()=>get()));assert.equal(reads,beforeConcurrent+1);
 const clock=Date.now;let now=clock();Date.now=()=>now;
 try{
  now+=3601000;version=3;response=await get();assert.equal(response.headers.get('CF-Cache-Status'),'UPDATING');
  assert.equal((await response.json()).version,2);await Promise.all(pending.splice(0));
  response=await get();assert.equal(response.headers.get('CF-Cache-Status'),'HIT');assert.equal((await response.json()).version,3);
  now+=90001000;response=await get();assert.equal(response.headers.get('CF-Cache-Status'),'MISS');
 }finally{Date.now=clock;}
 response=await get('/bai-hoc-toan-lop-5/');assert.equal(response.headers.get('CF-Cache-Status'),'MISS');
 const beforeAssets=assets;response=await get('/bai-hoc-toan-lop-5/?utm_source=bot');assert.equal(response.headers.get('CF-Cache-Status'),'HIT');assert.equal(assets,beforeAssets);
 response=await get('/dang-ky-kiem-tra-dau-vao/');assert.equal(response.status,200);assert.match(await response.text(),/<h1>/);
 for(const path of ['/dang-ky-kiem-tra-dau-vao','/dang-ky-kiem-tra-dau-vao/index.html']){
  response=await get(path+'?utm_source=test');assert.equal(response.status,308);assert.equal(response.headers.get('Location'),'/dang-ky-kiem-tra-dau-vao/?utm_source=test');
 }
 epoch='not-a-version';response=await get();assert.equal(response.status,503);
 assert(stored.every(key=>!key.includes('secret')&&!key.includes('unknown')&&!key.includes('child')));
 delete globalThis.caches;
 console.log('PASS: public cache MISS/HIT, 100 warm reads avoid origin; credentials/private/query/error/cookie bypass; global epoch/maintenance/restart; SWR/expiry/concurrent fills; canonical registration.');
})().catch(error=>{delete globalThis.caches;console.error(error);process.exitCode=1;});
