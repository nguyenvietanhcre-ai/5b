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
