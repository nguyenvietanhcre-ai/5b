const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const calls=[],context=vm.createContext({Intl,performance,Headers,Response,AbortSignal,AbortController,DOMException,setTimeout,clearTimeout,fetch:(url,options)=>new Promise(resolve=>calls.push({url,options,resolve})),module:{exports:{}}});
const root=path.resolve(__dirname,'../frontend');
vm.runInContext(fs.readFileSync(root+'/shared-requests.js','utf8'),context);
let source=fs.readFileSync(root+'/staff.js','utf8');assert(source.includes('return {routes,render,mount,unmount};'));
source=source.replace('return {routes,render,mount,unmount};','return {request};');vm.runInContext(source,context);
const request=context.module.exports.request;
async function tick(){await new Promise(r=>setTimeout(r,0));}
(async()=>{
 const old=request('accounts');const oldResult=old.then(()=>null,e=>e.name);await tick();
 const login=request('login',{login:'qa-only',password:'not-a-real-password'});await tick();
 calls[1].resolve(new Response(JSON.stringify({user:{id:7},csrf:'synthetic'})));await login;
 const fresh=request('accounts');await tick();assert.equal(calls.length,3,'New principal must not join previous in-flight GET');
 calls[0].resolve(new Response(JSON.stringify({rows:['old']})));assert.equal(await oldResult,'AbortError');
 calls[2].resolve(new Response(JSON.stringify({rows:['fresh']})));assert.equal((await fresh).rows[0],'fresh');
 const a=request('classes'),b=request('classes');await tick();assert.equal(calls.length,4,'Same principal shares in-flight reads');
 calls[3].resolve(new Response(JSON.stringify({rows:[]})));await Promise.all([a,b]);
 const stale401=request('accounts');const stale=stale401.then(()=>null,e=>e.name);await tick();
 const logout=request('logout',{});await tick();calls[5].resolve(new Response('{}'));await logout;
 calls[4].resolve(new Response('{}',{status:401}));assert.equal(await stale,'AbortError','Old 401 cannot invalidate newer principal');
 console.log('Staff request identity/late response isolation and same-principal dedup PASS');
})().catch(e=>{console.error(e);process.exitCode=1;});
