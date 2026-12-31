'use strict';
const PlatformAPI = (() => {
    const enabled = document.documentElement.dataset.backend === 'database';
    function maintenance(response) {
        if(response.headers.get('X-5BMath-Maintenance')==='1') {
            window.BackgroundWork?.observe(response);
            throw new Error('Hệ thống đang được cập nhật, vui lòng quay lại sau.');
        }
    }
    if(enabled) {
        // One check per document; ordinary API responses report later maintenance.
        void fetch('/api/site-visibility/check',{cache:'no-store',credentials:'same-origin'}).then(maintenance).catch(()=>{});
    }
    let snapshot = {authenticated:false};
    let sessionRevision = 0;
    let initialReads=null;
    function takeInitialRead(path){
        const batch=initialReads;
        if(!batch)return null;
        if(batch.revision!==sessionRevision||batch.account!==snapshot.account?.id||batch.csrf!==snapshot.csrf||batch.context!==familyContext||Date.now()>batch.until){initialReads=null;return null;}
        const value=batch.values[path];
        // Multiple components painted in the same task share one display.
        // A later event/poll reads the server again.
        if(value!==undefined)setTimeout(()=>{delete batch.values[path];},0);
        return value===undefined?null:structuredClone(value);
    }
    let familyContext = '', familyBootstrap, familyState=null, familyKnown=false, invalidating=false, familyChannel;
    function adoptFamily(result) {
        familyState=result?.authenticated?result:null;
        familyContext=familyState?.context||'';
        if(familyState)familyKnown=true;
        document.documentElement.classList.toggle('family-signed-in',Boolean(familyState));
        return familyState;
    }
    function unlockParentHere(current) {
        const entry=document.documentElement.dataset.page||'home';
        if(current?.activeProfile?.type!=='parent'||current.scope==='parent_full'||!(entry==='dashboard'||entry.startsWith('learn-')))return false;
        const app=document.querySelector('#app');
        if(app){
            app.replaceChildren();const section=document.createElement('section');section.className='card card-pad family-locked-shell';
            const heading=document.createElement('h2');heading.textContent='Ba mẹ xác nhận bằng mật khẩu';
            const message=document.createElement('p');message.textContent='Góc phụ huynh đã khóa. Nhập mật khẩu 5BMath để tiếp tục tại trang này.';
            const button=document.createElement('button');button.className='btn dark';button.textContent='Mở bằng mật khẩu';button.type='button';
            button.onclick=()=>window.FamilyProfiles?.open({target:'parent',stay:true,onSuccess:()=>location.reload()});
            section.append(heading,message,button);app.append(section);button.click();
        }
        return true;
    }
    function invalidateFamily() {
        initialReads=null;
        if(invalidating)return;invalidating=true;
        sessionRevision++;snapshot={authenticated:false};familyContext='';familyBootstrap=null;
        document.querySelector('#app')?.replaceChildren();document.querySelector('#modal-body')?.replaceChildren();
        document.querySelector('#modal')?.close();
        prepareFamily({force:true}).then(current=>{
            if(unlockParentHere(current))return;
            const destination=current?(window.FamilyProfiles?.destination(current)||((current.activeProfile?.type==='parent')?'/gia-dinh/?view=parent':current.activeProfile?.type==='child'?'/tai-khoan/':'/gia-dinh/')):'/gia-dinh/?mode=login';
            location.replace(destination);
        }).catch(()=>location.replace('/gia-dinh/?session=changed'));
    }
    if(enabled&&typeof BroadcastChannel==='function'){
        familyChannel=new BroadcastChannel('5bmath-family-context');
        familyChannel.onmessage=event=>{if(event.data?.type==='changed'&&event.data.source!==window.FamilyProfiles?.source&&familyKnown)invalidateFamily();};
    }
    if(enabled){
        addEventListener('family-state-updated',event=>adoptFamily(event.detail?.state));
        addEventListener('family-access-invalidated',()=>{if(familyKnown)invalidateFamily();});
        addEventListener('family-guest',()=>{if(familyKnown)invalidateFamily();});
        addEventListener('family-privilege-expired',event=>{adoptFamily(event.detail?.state);if(unlockParentHere(familyState))invalidating=true;});
        addEventListener('family-profile-changed',()=>{initialReads=null;sessionRevision++;snapshot={authenticated:false};document.querySelector('#app')?.replaceChildren();});
    }
    async function prepareFamily({force=false}={}) {
        if(force)familyBootstrap=null;
        if(!familyBootstrap)familyBootstrap=(async()=>{
            if(typeof window.FamilyProfiles?.refresh==='function')return adoptFamily(await window.FamilyProfiles.refresh({force}));
            const response=await fetch('/api/family/state',{credentials:'same-origin',cache:'no-store'});
            maintenance(response);
            if(response.status===404){familyContext='';return null;}
            const result=await response.json();
            if(!response.ok)throw new Error(result.error||'Chưa thể kiểm tra hồ sơ gia đình.');
            window.FamilyProfiles?.accept?.(result);
            return adoptFamily(result);
        })().catch(error=>{familyBootstrap=null;throw error;});
        return familyBootstrap;
    }
    function requestSignal(parent,timeoutMs=20000) {
        if(typeof AbortSignal.timeout === 'function' && (!parent || typeof AbortSignal.any === 'function')) {
            const timeout = AbortSignal.timeout(timeoutMs);
            return {signal:parent ? AbortSignal.any([parent,timeout]) : timeout,timedOut:()=>timeout.aborted&&!parent?.aborted,cleanup(){}};
        }
        const controller = new AbortController();
        const abort = () => controller.abort(parent.reason);
        let timedOut=false;
        const timer = setTimeout(() => {timedOut=true;controller.abort();},timeoutMs);
        if(parent?.aborted) abort();
        else parent?.addEventListener('abort',abort,{once:true});
        return {signal:controller.signal,timedOut:()=>timedOut&&!parent?.aborted,cleanup(){clearTimeout(timer);parent?.removeEventListener('abort',abort);}};
    }
    async function request(path, body, options = {}) {
        await prepareFamily();
        // Media requests bind to the profile that opened the player. Recheck
        // after the asynchronous family bootstrap and before sending a write.
        const boundContext = options.expectedFamilyContext !== undefined || options.expectedCsrf !== undefined;
        const checkBoundContext = () => {
            if (boundContext && (
                (options.expectedFamilyContext !== undefined && options.expectedFamilyContext !== familyContext) ||
                (options.expectedCsrf !== undefined && options.expectedCsrf !== snapshot.csrf) ||
                (options.owner !== undefined && options.owner !== snapshot.account?.id)
            )) throw new DOMException('Hồ sơ hoặc phiên học đã thay đổi.','AbortError');
        };
        checkBoundContext();
        if(options.owner!==undefined&&snapshot.account?.id!==options.owner)throw new DOMException('Phiên tài khoản đã thay đổi.','AbortError');
        // Presence only updates the online interval. Every business mutation
        // discards the initial display batch before it can change its values.
        if(body!==undefined&&path.split('?')[0]!=='heartbeat')initialReads=null;
        else {const initial=takeInitialRead(path);if(initial!==null)return initial;}
        const sessionCsrf = snapshot.csrf;
        const revision = sessionRevision;
        const authMutation = body !== undefined && ['auth/login','auth/register','auth/logout'].includes(path.split('?')[0]);
        const pending = requestSignal(options.signal,path==='practice-export-receipt'?5000:/^practice-ai\/jobs\/[a-f0-9]{32}\/process$/.test(path)?120000:20000);
        try {
            const target=body!==undefined&&(/^(?:exams\/\d+\/answers|lessons\/[a-z0-9-]+\/(?:complete|open))$/.test(path))?path+'?view=mutation':body===undefined&&path==='session'?'session?view=study':path;
            const response = await (window.SharedRequests?.fetch||fetch)('/api/v1/' + target, {
                method:body === undefined ? 'GET' : 'POST', credentials:'same-origin',
                requestIdentity:sessionRevision+':'+(snapshot.account?.id||'')+':'+(snapshot.csrf||''),headers:{...(familyContext?{'X-Family-Context':familyContext}:{}),...(body===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':snapshot.csrf || ''})},
                body:body === undefined ? undefined : JSON.stringify(body),signal:pending.signal,keepalive:Boolean(options.keepalive),
            });
            maintenance(response);
            let result;
            try{result=await response.json();}catch(_){const error=new Error('Máy chủ chưa trả kết quả hợp lệ. Em hãy thử lại sau ít phút.');error.status=response.ok?502:response.status;throw error;}
            checkBoundContext();
            if(familyKnown&&(response.status===401||result.familyAccessChanged||(Object.hasOwn(result,'authenticated')&&!result.authenticated&&snapshot.authenticated))){invalidateFamily();throw new DOMException('Hồ sơ hoặc quyền vừa thay đổi.','AbortError');}
            // A response sent for the previous login must not restore its profile/theme.
            if(!authMutation && revision !== sessionRevision) {
                throw new DOMException('Phiên tài khoản đã thay đổi.','AbortError');
            }
            if(options.owner !== undefined && (snapshot.account?.id !== options.owner || snapshot.csrf !== sessionCsrf)) {
                throw new DOMException('Phiên tài khoản đã thay đổi.','AbortError');
            }
            if(result.arenaDiscipline)snapshot={...snapshot,arenaDiscipline:result.arenaDiscipline};
            if (!response.ok) {const error=new Error(result.error || 'Không thể kết nối máy chủ.');error.status=response.status;error.details=result;throw error;}
            if(result.learningPatch){
                const patch=result.learningPatch;
                if(patch.owner!==snapshot.account?.id)throw new DOMException('Hồ sơ đã thay đổi.','AbortError');
                result={...snapshot,personalSummary:patch.personalSummary,state:{...snapshot.state,...patch.state,completed:{...snapshot.state?.completed,...patch.state.completed}}};
            }
            if(authMutation) sessionRevision++;
            if (Object.hasOwn(result,'authenticated')) {
                if(!authMutation && (snapshot.authenticated !== result.authenticated || snapshot.account?.id !== result.account?.id || snapshot.csrf !== result.csrf)) sessionRevision++;
                snapshot = result;
                if(typeof ThemeManager !== 'undefined') ThemeManager.sync(result);
            }
            if(body!==undefined&&path.split('?')[0]==='mascot'&&familyState)await window.FamilyProfiles?.refresh?.();
            if(body!==undefined){const route=path.split('?')[0],changed=/^(?:exams\/\d+\/submit|school-exams\/attempts\/[a-f0-9]{32}\/submit|learning-journey\/attempts\/[a-f0-9]{32}\/submit|practice-ai\/jobs\/[a-f0-9]{32}\/(?:confirm|retry|repair)|boss\/claim)$/.test(route)||(route==='game-claim'&&['release','leave','finish'].includes(body.action))||Boolean(result.room?.status==='finished');if(changed)window.BackgroundWork?.invalidate('journey');}
            return result;
        } catch(error) {
            if(pending.timedOut()){const timeout=new Error('Máy chủ chưa phản hồi kịp. Lựa chọn của em vẫn được giữ; em có thể thử lại.');timeout.name='TimeoutError';timeout.code='REQUEST_TIMEOUT';throw timeout;}
            throw error;
        } finally {
            pending.cleanup();
        }
    }
    let practiceCatalogue=null;
    async function bootstrapPage(view='identity') {
        initialReads=null;
        const revision=sessionRevision,pending=requestSignal();
        try{
            const response=await fetch('/api/v1/page-bootstrap?view='+encodeURIComponent(view),{credentials:'same-origin',cache:'no-store',signal:pending.signal});
            maintenance(response);const result=await response.json();
            if(sessionRevision!==revision)throw new DOMException('Hồ sơ đã thay đổi.','AbortError');
            if(!response.ok){const error=new Error(result.error||'Chưa thể tải trang.');error.status=response.status;throw error;}
            await window.FamilyProfiles?.init?.({config:result.config,state:result.family});
            if(sessionRevision!==revision)throw new DOMException('Hồ sơ đã thay đổi.','AbortError');
            adoptFamily(result.family);familyBootstrap=Promise.resolve(familyState);snapshot=result.snapshot;
            if(typeof ThemeManager!=='undefined')ThemeManager.sync(snapshot);
            if(result.initialReads)initialReads={revision:sessionRevision,account:snapshot.account?.id,csrf:snapshot.csrf,context:familyContext,values:result.initialReads,until:Date.now()+30000};
            const id=new URLSearchParams(location.search).get('id')||snapshot.state?.activeExam;
            if(view==='exam'&&snapshot.authenticated&&/^\d+$/.test(id||'')){const result=await request('exams/'+id);snapshot.state.exams[id]=result.exam;}
            return snapshot;
        }finally{pending.cleanup();}
    }
    async function bootstrapPractice(retried=false) {
        initialReads=null;
        const revision=sessionRevision,pending=requestSignal();
        try {
            const response=await fetch('/api/v1/practice-bootstrap?view=options',{credentials:'same-origin',cache:'no-store',signal:pending.signal});
            maintenance(response);
            const result=await response.json();
            if(sessionRevision!==revision)throw new DOMException('Hồ sơ đã thay đổi.','AbortError');
            if(!response.ok){const error=new Error(result.error||'Chưa thể mở Luyện tập.');error.status=response.status;throw error;}
            await window.FamilyProfiles?.init?.({config:result.config,state:result.family});
            adoptFamily(result.family);familyBootstrap=Promise.resolve(familyState);
            snapshot=result.snapshot;
            if(result.initialReads)initialReads={revision:sessionRevision,account:snapshot.account?.id,csrf:snapshot.csrf,context:familyContext,values:result.initialReads,until:Date.now()+30000};
            if(typeof ThemeManager!=='undefined')ThemeManager.sync(snapshot);
            practiceCatalogue={account:snapshot.account?.id,csrf:snapshot.csrf,context:familyContext,value:result.practice};
            return snapshot;
        } catch(error) {
            if(error.status===409&&!retried){await window.FamilyProfiles?.init?.();return bootstrapPractice(true);}
            throw error;
        } finally {pending.cleanup();}
    }
    function takePracticeCatalogue(){
        const value=practiceCatalogue;practiceCatalogue=null;
        return value&&value.account===snapshot.account?.id&&value.csrf===snapshot.csrf&&value.context===familyContext?value.value:null;
    }
    async function refresh({compact=false,view='',initialFamily}={}) {
        // init() has just read this exact context. Explicit refreshes still recheck.
        if(initialFamily && initialFamily===window.FamilyProfiles?.state) {
            familyBootstrap=Promise.resolve(adoptFamily(initialFamily));
        }
        const family=await prepareFamily({force:!initialFamily||initialFamily!==window.FamilyProfiles?.state});
        if(family&&family.activeProfile?.type!=='child'&&(compact||!family.selectedChildId||family.scope!=='parent_full')){
            snapshot={authenticated:true,familyParent:true,csrf:family.csrf,name:'',account:null,state:{}};
            return snapshot;
        }
        await request('session'+(/^\/(nang-cap|thanh-toan)\/$/.test(location.pathname)?'?view=plans':compact?'?view=identity':view==='practice'?'?view=practice':view==='study'?'?view=study':''));
        const id=new URLSearchParams(location.search).get('id');
        if(snapshot.authenticated && /^\/(lam-de|ket-qua-thi)\/$/.test(location.pathname) && /^\d+$/.test(id || '')) {
            const result=await request('exams/'+id);
            snapshot.state.exams[id]=result.exam;
        }
        return snapshot;
    }
    async function logout() {
        const family=await prepareFamily({force:true});
        if(!family)return request('auth/logout',{});
        const response=await fetch('/api/family/logout',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-CSRF-Token':family.csrf,'X-Family-Context':family.context},body:'{}'});
        const result=await response.json();if(!response.ok)throw new Error(result.error||'Chưa đăng xuất được.');
        familyChannel?.postMessage({type:'changed',source:window.FamilyProfiles?.source});invalidateFamily();return result;
    }
    return {enabled,request,prepareFamily,adoptFamily,invalidateFamily,unlockParentHere,get familyContext(){return familyContext;},get familyState(){return familyState;},get snapshot(){return snapshot;},
        refresh,logout,bootstrapPractice,bootstrapPage,takePracticeCatalogue,takeInitialRead,
        async authenticate(kind, values,{compact=false}={}) { return request('auth/' + kind+(compact?'?view=identity':''),values); }};
})();
