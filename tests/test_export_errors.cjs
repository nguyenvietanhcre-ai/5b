'use strict';
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(path.join(__dirname,'../frontend/platform-api.js'),'utf8');
function api(fetchImpl,signals=AbortSignal){
 const context={document:{documentElement:{dataset:{backend:'static'},classList:{toggle(){}}}},window:{FamilyProfiles:{refresh:async()=>null}},fetch:fetchImpl,AbortSignal:signals,AbortController,DOMException,setTimeout,clearTimeout,URLSearchParams,structuredClone,console};
 vm.createContext(context);vm.runInContext(source+'\nglobalThis.testAPI=PlatformAPI;',context);return context.testAPI;
}
(async()=>{
 const expired={timeout(){const c=new AbortController();c.abort(new DOMException('Timeout','TimeoutError'));return c.signal;},any:AbortSignal.any};
 await assert.rejects(api(async(_,o)=>{throw o.signal.reason;},expired).request('practice-export-check',{}),e=>e.code==='REQUEST_TIMEOUT'&&e.name==='TimeoutError'&&!e.message.includes('kiểm tra mạng'));
 const parent=new AbortController();parent.abort(new DOMException('Hồ sơ đã thay đổi','AbortError'));
 await assert.rejects(api(async()=>{throw parent.signal.reason;},expired).request('practice-export-check',{}, {signal:parent.signal}),e=>e===parent.signal.reason&&e.name==='AbortError'&&e.code!=='REQUEST_TIMEOUT');
 for(const [status,expected]of [[503,503],[200,502]])await assert.rejects(api(async()=>new Response('<html>unavailable</html>',{status})).request('practice-exports',{}),e=>e.status===expected&&!e.message.includes('<html>'));
 assert.equal((await api(async()=>Response.json({ready:true})).request('practice-export-check',{})).ready,true);
 const elements=[];
 global.document={body:{append(){}},createElement(tag){const e={tag,children:[],append(...v){this.children.push(...v);},addEventListener(){},showModal(){},focus(){},close(){},remove(){},style:{}};elements.push(e);return e;}};
 const ui=require('../frontend/ui-controls.js');
 const slow=new Error('Máy chủ chưa phản hồi kịp');slow.name='TimeoutError';slow.code='REQUEST_TIMEOUT';const dialog=ui.showExportError(slow);
 assert.equal(dialog.children[0].textContent,'Chưa nhận được kết quả');assert.equal(dialog.children[1].textContent,slow.message);
 const offline=ui.showExportError(new TypeError('Failed to fetch'));assert.equal(offline.children[0].textContent,'Chưa thể kết nối');
 delete global.document;
 console.log('PASS: timeout, profile cancellation, non-JSON HTTP, success and export dialog classifications');
})().catch(e=>{console.error(e);process.exitCode=1});
