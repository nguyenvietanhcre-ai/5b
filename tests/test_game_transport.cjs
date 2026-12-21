'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[2]||path.resolve(__dirname,'../frontend/game-session.js'),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function fixture(initial={version:1,websocket:false,games:[]}){
 let now=1000000,nextResponse=initial;const sockets=[],requests=[],timers=[],events=[];
 class Clock extends Date{static now(){return now;}}
 class Socket{constructor(url,protocols){this.url=url;this.protocols=protocols;this.readyState=0;sockets.push(this);}close(){this.readyState=3;this.onclose?.();}}
 const document={hidden:false,activeElement:null,addEventListener(){},dispatchEvent(event){events.push(event);},getElementById(){return null;},querySelectorAll(){return[];}};
 const PlatformAPI={snapshot:{account:{id:1},authenticated:true,csrf:'csrf-one'},familyContext:'context-one',familyState:{activeProfile:{type:'child'},scope:'child'},request(){throw Error('Capability must not use the authenticated API error handler');}};
 const context={document,window:{addEventListener(){}},PlatformAPI,WebSocket:Socket,location:{href:'https://qa.example.test/dau-tri/',origin:'https://qa.example.test',protocol:'https:',pathname:'/dau-tri/'},
  Date:Clock,URL,URLSearchParams,AbortController,DOMException,crypto:globalThis.crypto,CustomEvent:class{constructor(type,options){this.type=type;this.detail=options?.detail;}},
  btoa:value=>Buffer.from(value,'binary').toString('base64'),unescape,encodeURIComponent,
  setTimeout(fn,delay){const t={fn,delay,cancelled:false};timers.push(t);return t;},clearTimeout(t){if(t)t.cancelled=true;},setInterval(){return{};},clearInterval(){},
  fetch(url,options){requests.push({url,options});if(typeof nextResponse==='function')return nextResponse(url,options);return Promise.resolve(nextResponse?.ok===false?nextResponse:{ok:true,json:async()=>nextResponse});},module:{exports:{}}};
 vm.runInNewContext(source,context,{filename:'game-session.js'});
 return {game:context.module.exports,context,sockets,requests,timers,events,advance(ms){now+=ms;},response(value){nextResponse=value;},room(id='A',mode='boss',status='open'){context.module.exports.setRoomView({id,mode,status});}};
}
(async()=>{
 let checks=0;
 const cloud=fixture();cloud.room();cloud.room('B');await flush();assert.equal(cloud.requests.length,1);assert.equal(cloud.sockets.length,0);assert.equal(cloud.game.liveReady('boss','B'),false);
 cloud.advance(299999);cloud.room('C');await flush();assert.equal(cloud.requests.length,1);assert.equal(cloud.sockets.length,0);checks++;
 const native=fixture({version:1,websocket:true,games:['boss','duel']});native.room();await flush();assert.equal(native.sockets.length,1);
 const first=native.sockets[0];first.readyState=1;first.onopen();assert.equal(native.game.liveReady('boss','A'),true);
 native.room('B');assert.equal(native.sockets.length,2);assert.equal(first.readyState,3);const count=native.events.length;first.onmessage({data:'{}'});assert.equal(native.events.length,count);checks++;
 const legacy=fixture({ok:false,status:401});legacy.room();await flush();assert.equal(legacy.sockets.length,0);assert.equal(legacy.context.PlatformAPI.snapshot.account.id,1);
 legacy.advance(29999);legacy.room('B');await flush();assert.equal(legacy.requests.length,1);
 legacy.advance(2);legacy.response({version:1,websocket:true,games:['boss']});legacy.room('C');await flush();assert.equal(legacy.requests.length,2);assert.equal(legacy.sockets.length,1);checks++;
 const delayed=fixture();let resolve;delayed.response(()=>new Promise(done=>{resolve=done;}));delayed.room('old');delayed.room('latest');await flush();assert.equal(delayed.requests.length,1);resolve({ok:true,json:async()=>({version:1,websocket:true,games:['boss']})});await flush();assert.equal(delayed.sockets.length,1);assert.equal(new URL(delayed.sockets[0].url).searchParams.get('room'),'latest');checks++;
 const profile=fixture();const replies=[];profile.response(()=>new Promise(done=>replies.push(done)));profile.room('old');await flush();profile.context.PlatformAPI.familyContext='context-two';profile.context.PlatformAPI.snapshot.account.id=2;profile.room('new');await flush();assert.equal(profile.requests.length,2);
 replies[0]({ok:true,json:async()=>({version:1,websocket:true,games:['boss']})});await flush();assert.equal(profile.sockets.length,0);
 replies[1]({ok:true,json:async()=>({version:1,websocket:false,games:[]})});await flush();assert.equal(profile.sockets.length,0);checks++;
 const ended=fixture();let finish;ended.response(()=>new Promise(done=>{finish=done;}));ended.room();await flush();ended.room('A','boss','finished');finish({ok:true,json:async()=>({version:1,websocket:true,games:['boss']})});await flush();assert.equal(ended.sockets.length,0);checks++;
 const malformed=fixture({version:0,websocket:true,games:['boss']});malformed.room();await flush();assert.equal(malformed.sockets.length,0);checks++;
 const limited=fixture({version:1,websocket:true,games:['boss']});limited.room('A','duel');await flush();assert.equal(limited.sockets.length,0);limited.room('B','boss');assert.equal(limited.sockets.length,1);assert.equal(limited.requests.length,1);checks++;
 const hidden=fixture({version:1,websocket:true,games:['boss']});hidden.context.document.hidden=true;hidden.room();await flush();assert.equal(hidden.requests.length,0);assert.equal(hidden.sockets.length,0);hidden.context.document.hidden=false;hidden.room();await flush();assert.equal(hidden.sockets.length,1);checks++;
 const gone=fixture();let release;gone.response(()=>new Promise(done=>{release=done;}));gone.room();await flush();gone.game.setRoomView(null);release({ok:true,json:async()=>({version:1,websocket:true,games:['boss']})});await flush();assert.equal(gone.sockets.length,0);checks++;
 const unsupported=fixture();delete unsupported.context.WebSocket;unsupported.room();await flush();assert.equal(unsupported.requests.length,0);assert.equal(unsupported.sockets.length,0);checks++;
 const retry=fixture({version:1,websocket:true,games:['boss']});retry.room();await flush();retry.sockets[0].onclose();const timer=retry.timers.find(t=>!t.cancelled);assert(timer&&timer.delay>=2000&&timer.delay<=2500);retry.context.PlatformAPI.familyContext='different-owner-context';timer.fn();assert.equal(retry.sockets.length,1);checks++;
 const timeout=fixture();timeout.response((url,options)=>new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new DOMException('Stopped','AbortError')))));timeout.room();await flush();const deadline=timeout.timers.find(t=>!t.cancelled&&t.delay===6000);assert(deadline);deadline.fn();await flush();assert.equal(timeout.sockets.length,0);timeout.advance(29999);timeout.room('B');await flush();assert.equal(timeout.requests.length,1);checks++;
 for(const request of cloud.requests){assert.equal(request.url,'/api/v1/games/capabilities');assert.equal(request.options.credentials,'same-origin');assert.equal(request.options.cache,'no-store');assert(!Object.keys(request.options.headers).some(k=>/csrf|family/i.test(k)));}
 console.log(JSON.stringify({passed:true,cases:checks,syntheticOnly:true,realNetwork:false,cloudWebSocketAttempts:cloud.sockets.length,existingPollingScheduleUnchanged:true}));
})().catch(error=>{console.error(error);process.exitCode=1;});
