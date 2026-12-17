'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const source=fs.readFileSync('scripts/pages-worker.mjs','utf8').replace('const liveBackend = false; // BUILD_LIVE_BACKEND','const liveBackend = true; // BUILD_LIVE_BACKEND').replace('new Set([]); // BUILD_PUBLIC_ASSET_FILES',"new Set(['/app.js','/styles.css']); // BUILD_PUBLIC_ASSET_FILES").replace('const publicAssetPrefixes = []; // BUILD_PUBLIC_ASSET_PREFIXES',"const publicAssetPrefixes = ['/arena-art/']; // BUILD_PUBLIC_ASSET_PREFIXES");
 const worker=(await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'))).default;
 let hidden=false,assets=0,checks=0,mutations=0,rpcs=0;
 const maintenance=()=>new Response('Hệ thống đang được cập nhật, vui lòng quay lại sau.',{status:503,headers:{'Content-Type':'text/html','X-5BMath-Maintenance':'1','Cache-Control':'no-store'}});
 // The real backend enforces maintenance on its API request. Model that guard
 // here too; the gateway now forwards each API once instead of a separate RPC.
 const env={ASSETS:{fetch:async r=>{assets++;return new Response('normal '+new URL(r.url).pathname,{status:200});}},BACKEND:{fetch:async r=>{rpcs++;const p=new URL(r.url).pathname;if(p==='/api/site-visibility/check'){checks++;return hidden?maintenance():new Response(null,{status:204});}const exempt=p.startsWith('/api/staff/site-visibility')||p.startsWith('/quan-tri/bao-tri')||p==='/api/health'||p==='/api/webhooks/sepay';if(hidden&&!exempt)return maintenance();if(p==='/api/v1/lessons/x/assets/protected.svg')return new Response('Authentication required',{status:401});if(r.method==='POST')mutations++;return new Response('admin or operational',{status:200});}}};
 for(const closed of [false,true])for(const path of ['/xem-hoat-canh.js','/geometry-pilot.js','/ai-feedback.css','/trial-experience.js','/ui-review/demo-1.js','/ui-review/assets/mascot.webp'])for(const method of ['GET','HEAD']){hidden=closed;const oldAssets=assets,oldRPC=rpcs;const response=await worker.fetch(new Request('https://5bmath.vn'+path,{method,headers:{'If-None-Match':'"old-deployment"'}}),env);assert.equal(response.status,404);assert.equal(await response.text(),'');assert.equal(response.headers.get('Cache-Control'),'no-store');assert.equal(assets,oldAssets);assert.equal(rpcs,oldRPC);}
 for(const path of ['/','/app.js','/unknown/','/api/v1/preferences','/api/local-pilot/catalogue','/robots.txt','/sitemap.xml']){
  hidden=true;const old=assets,oldWrites=mutations,oldRPC=rpcs;const r=await worker.fetch(new Request('https://5bmath.vn'+path,{method:'POST',body:'original bytes'}),env);assert.equal(r.status,503);assert.match(await r.text(),/Hệ thống/);assert.equal(assets,old);assert.equal(mutations,oldWrites);assert.equal(rpcs,oldRPC+1);
 }
 for(const path of ['/app.js','/styles.css','/arena-art/qa.webp'])for(const method of ['GET','HEAD']){const old=rpcs;assert.equal((await worker.fetch(new Request('https://5bmath.vn'+path,{method}),env)).status,200);assert.equal(rpcs,old);}
 const head=await worker.fetch(new Request('https://5bmath.vn/unknown',{method:'HEAD'}),env);assert.equal(head.status,503);assert.equal(await head.text(),'');
 for(const path of ['/quan-tri/bao-tri/','/api/staff/site-visibility','/api/staff/site-visibility/session','/api/staff/site-visibility/login']){const old=checks;assert.equal((await worker.fetch(new Request('https://5bmath.vn'+path),env)).status,200);assert.equal(checks,old);}
 for(const[path,method]of [['/api/health','GET'],['/api/webhooks/sepay','POST']]){const old=checks;assert.equal((await worker.fetch(new Request('https://5bmath.vn'+path,{method}),env)).status,200);assert.equal(checks,old);}
 hidden=false;const normal=await worker.fetch(new Request('https://5bmath.vn/'),env);assert.equal(await normal.text(),'normal /');
 const oldRPC=rpcs,oldAssets=assets;assert.equal((await worker.fetch(new Request('https://5bmath.vn/api/v1/lessons/x/assets/protected.svg'),env)).status,401);assert.equal(rpcs,oldRPC+1);assert.equal(assets,oldAssets);
 const failed={...env,BACKEND:{fetch:async()=>{throw Error('unavailable');}}};assert.equal((await worker.fetch(new Request('https://5bmath.vn/'),failed)).status,503);assert.equal((await worker.fetch(new Request('https://5bmath.vn/'),{})).status,503);
 const unavailable={...env,BACKEND:{fetch:async()=>Response.json({error:'storage unavailable'},{status:503})}};
 const fallback=await worker.fetch(new Request('https://5bmath.vn/lesson/'),unavailable);assert.equal(fallback.status,503);assert.match(fallback.headers.get('Content-Type'),/text\/html/);assert.match(await fallback.text(),/Hệ thống đang được cập nhật/);
 console.log('PASS: protected requests stay blocked before mutations; APIs one RPC, public assets zero RPC; recovery/health/webhook and fail-closed document gateway preserved');
})().catch(e=>{console.error(e);process.exitCode=1;});
