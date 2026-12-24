/* One in-flight read per principal/context. No settled/private response cache. */
(function(global){'use strict';
    if(global.SharedRequests)return;
    const pending=new Map(),metrics=[];
    const route=url=>String(url).split('?')[0].replace(/[0-9a-f]{16,}/gi,':key').replace(/\d+/g,':id');
    function record(url,start,shared,status){metrics.push({route:route(url),ms:Math.round(performance.now()-start),shared,status});if(metrics.length>128)metrics.shift();}
    function request(url,options={}){
        const {requestIdentity='',...init}=options,start=performance.now();
        if((init.method||'GET').toUpperCase()!=='GET')return fetch(url,init).then(r=>{record(url,start,false,r.status);return r;});
        if(init.signal?.aborted)return Promise.reject(init.signal.reason||new DOMException('Aborted','AbortError'));
        const key=JSON.stringify([String(url),requestIdentity,[...new Headers(init.headers||{}).entries()]]);
        let entry=pending.get(key),shared=Boolean(entry);
        if(!entry){
            const controller=new AbortController();entry={controller,users:0,done:false};pending.set(key,entry);
            entry.promise=fetch(url,{...init,signal:controller.signal}).finally(()=>{entry.done=true;if(pending.get(key)===entry)pending.delete(key);});
        }
        entry.users++;
        return new Promise((resolve,reject)=>{
            let finished=false;
            const clean=()=>{init.signal?.removeEventListener('abort',abort);entry.users--;if(!entry.users&&!entry.done)entry.controller.abort();};
            const abort=()=>{if(finished)return;finished=true;clean();reject(init.signal.reason||new DOMException('Aborted','AbortError'));};
            init.signal?.addEventListener('abort',abort,{once:true});
            entry.promise.then(response=>{if(finished)return;finished=true;clean();record(url,start,shared,response.status);resolve(response.clone());},error=>{if(finished)return;finished=true;clean();record(url,start,shared,0);reject(error);});
        });
    }
    global.SharedRequests={fetch:request,metrics:()=>metrics.map(x=>({...x})),pending:()=>pending.size};
})(typeof globalThis!=='undefined'?globalThis:this);

/* Shared lifecycle and count hints. No cached value authorizes a mutation. */
(function(g){'use strict';
 if(g.BackgroundWork||typeof document==='undefined')return;
 const flights=new Map(),resumes=new Map(),prefix='5bmath-count-v2:',channel=typeof BroadcastChannel==='function'?new BroadcastChannel('5bmath-background-v2'):null;
 const visible=()=>!document.hidden&&navigator.onLine!==false;
 const identity=()=>{const p=typeof PlatformAPI==='undefined'?null:PlatformAPI;if(!p?.snapshot?.authenticated||!p.snapshot.account?.id)return '';return JSON.stringify([p.snapshot.account.id,p.familyState?.activeProfile?.childId||p.snapshot.state?.studentId||'',p.familyState?.activeProfile?.type||'']);};
 function single(key,fn){if(flights.has(key))return flights.get(key);const task=Promise.resolve().then(fn).finally(()=>{if(flights.get(key)===task)flights.delete(key);});flights.set(key,task);return task;}
 function resume(key,fn,minimum=1000){if(!visible())return;const at=Date.now(),old=resumes.get(key);if(old&&at-old<minimum)return;resumes.set(key,at);return single('resume:'+key,fn);}
 function counts(value){const out={};for(const k of['unreadCount','total','newEvents','newResults'])if(Number.isSafeInteger(value?.[k])&&value[k]>=0)out[k]=value[k];return out;}
 function keyFor(scope,who=identity()){return prefix+scope+':'+who;}
 function cached(scope,ttl=300000){try{const x=JSON.parse(localStorage.getItem(keyFor(scope))||'null');return x&&Date.now()>=x.at&&Date.now()-x.at<ttl?x.value:null;}catch{return null;}}
 function publish(scope,value){const who=identity();if(!who)return;const record={at:Date.now(),value:counts(value)};try{localStorage.setItem(keyFor(scope,who),JSON.stringify(record));}catch{}channel?.postMessage({type:'count',who,scope,...record});}
 async function readCount(scope,loader,{force=false}={}){const who=identity(),started=Date.now();if(!who||!visible())return null;
  const perform=async()=>{if(identity()!==who||!visible())return null;const prior=cached(scope);let recent=false;try{recent=JSON.parse(localStorage.getItem(keyFor(scope,who))||'null')?.at>=started-1000;}catch{}if(prior&&(!force||recent))return prior;const result=await loader();if(identity()!==who)return null;publish(scope,result);return result;};
  const fallback=async()=>{const key='5bmath-count-lease:'+scope+':'+who,token=Math.random().toString(36).slice(2)+':'+Date.now();
   for(let n=0;n<30&&identity()===who&&visible();n++){const value=cached(scope);if(value&&!force)return value;
    try{const lease=JSON.parse(localStorage.getItem(key)||'null');if(!lease||lease.until<=Date.now()){localStorage.setItem(key,JSON.stringify({token,until:Date.now()+15000}));await new Promise(r=>setTimeout(r,25));if(JSON.parse(localStorage.getItem(key)||'null')?.token===token){try{return await perform();}finally{if(JSON.parse(localStorage.getItem(key)||'null')?.token===token)localStorage.removeItem(key);}}}}catch{return perform();}
    await new Promise(r=>setTimeout(r,100));
   }return cached(scope);
  };
  return single('count:'+scope+':'+who,()=>navigator.locks?.request?navigator.locks.request('5bmath-count:'+scope+':'+who,perform):fallback());
 }
 function invalidate(scope='journey'){try{localStorage.removeItem(keyFor(scope));}catch{}channel?.postMessage({type:'invalidate',who:identity(),scope});g.dispatchEvent(new CustomEvent('5bmath-count-invalidated',{detail:{scope}}));}
 function notify(data){if(data.who!==identity())return;if(data.type==='count')g.dispatchEvent(new CustomEvent('5bmath-count-shared',{detail:{scope:data.scope,value:data.value}}));if(data.type==='invalidate')g.dispatchEvent(new CustomEvent('5bmath-count-invalidated',{detail:{scope:data.scope}}));}
 if(channel)channel.onmessage=e=>notify(e.data||{});
 g.addEventListener('storage',event=>{if(event.key?.startsWith(prefix)){try{const record=JSON.parse(event.newValue||'null');if(record&&event.key.endsWith(':'+identity()))g.dispatchEvent(new CustomEvent('5bmath-count-shared',{detail:{scope:event.key.slice(prefix.length).split(':')[0],value:record.value}}));}catch{}}});
 for(const event of['family-profile-changed','family-access-invalidated','family-guest'])g.addEventListener(event,()=>{resumes.clear();});
 let maintenance=false;
 function observe(response){if(response?.status===503&&response.headers?.get('X-5BMath-Maintenance')==='1'&&!maintenance){maintenance=true;g.dispatchEvent(new CustomEvent('5bmath-maintenance'));const el=document.createElement('section');el.id='site-maintenance';el.setAttribute('role','alert');el.style.cssText='position:fixed;inset:0;z-index:2147483000;display:grid;place-content:center;padding:2rem;background:#FFF9ED;color:#203A32;text-align:center';const h=document.createElement('h1'),p=document.createElement('p');h.textContent='5BMath đang được cập nhật';p.textContent='Em giữ nguyên trang này và quay lại sau ít phút nhé.';el.append(h,p);(document.body||document.documentElement).append(el);}return response;}
 const originalFetch=g.fetch?.bind(g);
 if(originalFetch)g.fetch=async function(input,init){const target=new URL(typeof input==='string'||input instanceof URL?input:input.url,location.href);if(maintenance&&target.origin===location.origin&&target.pathname.startsWith('/api/')&&!/^\/api\/(?:staff\/|family\/logout)/.test(target.pathname))throw new DOMException('Trang đang được cập nhật.','AbortError');const response=await originalFetch(input,init);try{const url=new URL(typeof input==='string'||input instanceof URL?input:input.url,location.href);if(url.origin===location.origin&&url.pathname.startsWith('/api/'))observe(response);}catch{}return response;};
 g.BackgroundWork={visible:()=>visible()&&!maintenance,single,resume,cached,readCount,publish,invalidate,observe,identity,get maintenance(){return maintenance;}};
})(typeof globalThis==='undefined'?window:globalThis);
