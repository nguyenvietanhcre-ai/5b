const demoPath = '/api/database-demo';
const samplePath = '/api/database-demo/samples';
const sampleQuery = '__DEMO_REPORT_SQL__';
const headers = { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
const liveBackend = false; // BUILD_LIVE_BACKEND
const maintenanceUnavailable=()=>new Response('<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Hệ thống đang được cập nhật | 5BMath</title><body style="margin:0;padding:24px;background:#FFF9ED;color:#203A32;font:18px/1.6 Arial;text-align:center"><main style="max-width:640px;margin:15vh auto"><p>5BMath · Gieo Mầm Toán</p><h1>Hệ thống đang được cập nhật</h1><p>Vui lòng quay lại sau.</p></main></body></html>',{status:503,headers:{...headers,'Content-Type':'text/html; charset=utf-8','Retry-After':'300','X-Robots-Tag':'noindex','X-5BMath-Maintenance':'1'}});

const legacyRedirects = {}; // BUILD_LEGACY_REDIRECTS
const publicAssetFiles = new Set([]); // BUILD_PUBLIC_ASSET_FILES
const publicAssetPrefixes = []; // BUILD_PUBLIC_ASSET_PREFIXES
const publicPagePaths = new Set([]); // BUILD_PUBLIC_PAGE_PATHS
const publicCacheBuild = ''; // BUILD_PUBLIC_CACHE_VERSION
// Capabilities is already answered without a DO/SQL read; keep its direct path.
const publicAPIs = new Set(['/api/website/legal']);
const publicCacheControl = 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400';
const publicFills = new Map();
const canonicalAliases = {'/dang-ky-kiem-tra-dau-vao':'/dang-ky-kiem-tra-dau-vao/', '/dang-ky-kiem-tra-dau-vao/index.html':'/dang-ky-kiem-tra-dau-vao/'};

function cacheCandidate(request) {
    const url=new URL(request.url);
    if(!['GET','HEAD'].includes(request.method)||!publicCacheBuild)return false;
    const alias=canonicalAliases[url.pathname]||legacyRedirects[url.pathname]||legacyRedirects[url.pathname+'/'];
    if(!publicAPIs.has(url.pathname)&&!publicPagePaths.has(url.pathname)&&!publicPagePaths.has(alias))return false;
    if(['Cookie','Authorization','X-Family-Context','X-CSRF-Token','Range'].some(name=>request.headers.has(name)))return false;
    if(/(?:no-cache|no-store)/i.test(request.headers.get('Cache-Control')||''))return false;
    // Tracking keys may share a static document. Unknown/API query inputs never do.
    return [...url.searchParams.keys()].every(name=>!publicAPIs.has(url.pathname)&&/^(?:utm_(?:source|medium|campaign|term|content)|gclid|fbclid)$/.test(name));
}

async function publicCachedResponse(request,env,ctx) {
    if(!cacheCandidate(request)||!globalThis.caches?.default)return null;
    const url=new URL(request.url), api=publicAPIs.has(url.pathname), cache=globalThis.caches.default;
    // A single globally coordinated DO owner supplies an epoch. Warm reads of
    // this control endpoint do not execute SQLite or durable-storage queries.
    // Successful admin writes rotate it after commit, before their HTTP reply,
    // across all colos. Failed/unauthorized requests cannot evict public data.
    const controlURL=new URL('/api/public-cache/state',url);
    let control;
    try {
        const probe=await env.BACKEND.fetch(new Request(controlURL,{method:'GET'}));
        if(probe.status!==200)return probe.headers.get('X-5BMath-Maintenance')==='1'?probe:maintenanceUnavailable();
        control=await probe.json();
        if(!/^[a-f0-9]{40}$/.test(control.version))return maintenanceUnavailable();
    } catch {return maintenanceUnavailable();}
    const alias=canonicalAliases[url.pathname]||legacyRedirects[url.pathname]||legacyRedirects[url.pathname+'/'];
    if(alias&&publicPagePaths.has(alias))return new Response(null,{status:308,headers:{...headers,Location:alias+url.search}});
    const key=new Request(new URL('/__5bmath_public_cache__/'+publicCacheBuild+'/'+control.version+url.pathname,url),{method:'GET'});
    const present=(response,status,at)=>{
        const result=new Response(request.method==='HEAD'?null:response.body,response);
        result.headers.delete('X-5BMath-Cached-At');
        result.headers.set('Cache-Control',publicCacheControl);
        result.headers.set('CF-Cache-Status',status);
        result.headers.set('X-5BMath-Cache',status);
        result.headers.set('Age',String(Math.max(0,Math.floor((Date.now()-at)/1000))));
        return result;
    };
    const fill=async()=>{
        const id=key.url;
        if(!publicFills.has(id)){
            const work=(async()=>{
                // Store one identity representation; compression is negotiated
                // again at delivery, never inherited from the first visitor.
                const sourceHeaders=new Headers(request.headers);
                sourceHeaders.set('Accept-Encoding','identity');
                const source=new Request(request.url,{method:'GET',headers:sourceHeaders});
                const response=await (api?env.BACKEND:env.ASSETS).fetch(source);
                const type=response.headers.get('Content-Type')||'';
                const allowed=response.status===200&&!response.headers.has('Set-Cookie')&&
                    !/(?:\*|cookie|authorization)/i.test(response.headers.get('Vary')||'')&&
                    (!api||response.headers.get('X-5BMath-Public-Cache')==='1'&&/application\/json/i.test(type))&&
                    (api||/^(?:text\/html|text\/plain|application\/xml)/i.test(type));
                if(!allowed)return response;
                const at=Date.now(), saved=new Response(response.clone().body,response);
                saved.headers.set('Cache-Control','public, max-age=90000');
                saved.headers.set('X-5BMath-Cached-At',String(at));
                // Cache API does not implement SWR. Retain a bounded stale copy
                // internally and implement the 1h/24h windows explicitly here.
                try {await cache.put(key,saved);} catch { /* cache failure keeps origin available */ }
                return present(response,'MISS',at);
            })();
            publicFills.set(id,work);
            work.finally(()=>publicFills.delete(id)).catch(()=>{});
        }
        return (await publicFills.get(id)).clone();
    };
    let hit;
    try {hit=await cache.match(key);}catch {return fill();}
    const at=Number(hit?.headers.get('X-5BMath-Cached-At'));
    const age=(Date.now()-at)/1000;
    if(hit&&Number.isFinite(at)&&at>0&&age>=0&&age<3600)return present(hit,'HIT',at);
    if(hit&&Number.isFinite(at)&&at>0&&age>=3600&&age<90000&&ctx?.waitUntil){
        ctx.waitUntil(fill().catch(()=>{}));
        return present(hit,'UPDATING',at);
    }
    return fill();
}
// Deleted paths must not reach ASSETS: a conditional request can otherwise
// revalidate a cached asset from an older Pages deployment.
const retiredAssetFiles = new Set(['/xem-hoat-canh.css','/xem-hoat-canh.js','/geometry-pilot.js','/ai-feedback.js','/ai-feedback.css','/trial-experience.js','/trial-experience.css','/ui-review/common.css','/ui-review/common.js','/ui-review/demo-1.css','/ui-review/demo-1.js','/ui-review/demo-2.css','/ui-review/demo-2.js','/ui-review/demo-3.css','/ui-review/demo-3.js','/ui-review/assets/logo.svg','/ui-review/assets/mascot.webp']);
function backendAPI(pathname){return pathname.startsWith('/api/v1/')||pathname.startsWith('/api/staff/')||pathname.startsWith('/api/local-pilot/')||pathname.startsWith('/api/family/')||pathname.startsWith('/api/trial/')||pathname.startsWith('/api/website/')||['/api/webhooks/sepay','/api/health','/api/grade','/api/site-visibility/check','/api/public-cache/state'].includes(pathname);}
export default {
    async fetch(request, env, ctx) {
        const pathname = new URL(request.url).pathname;
        if(['GET','HEAD'].includes(request.method)&&retiredAssetFiles.has(pathname))return new Response(null,{status:404,headers:{...headers,'X-Robots-Tag':'noindex'}});
        if(['GET','HEAD'].includes(request.method)&&(publicAssetFiles.has(pathname)||publicAssetPrefixes.some(prefix=>pathname.startsWith(prefix))))return env.ASSETS.fetch(request);
        if(liveBackend){
            if(!env.BACKEND)return maintenanceUnavailable();
            const recovery=pathname==='/quan-tri/bao-tri/'||pathname==='/quan-tri/bao-tri'||['/api/staff/site-visibility','/api/staff/site-visibility/login','/api/staff/site-visibility/session','/api/staff/site-visibility/logout'].includes(pathname);
            if(recovery){try{return await env.BACKEND.fetch(request);}catch{return maintenanceUnavailable();}}
            let cached;
            try {cached=await publicCachedResponse(request,env,ctx);}catch{return maintenanceUnavailable();}
            if(cached)return request.method==='HEAD'?new Response(null,cached):cached;
            // The backend guards maintenance, authentication and ownership on
            // every API request. A separate visibility RPC repeats that work.
            if(backendAPI(pathname)){try{return await env.BACKEND.fetch(request);}catch{return Response.json({error:'Máy chủ đang bận. Em hãy thử lại.'},{status:503,headers});}}
            const operational=(pathname==='/api/health'&&['GET','HEAD'].includes(request.method))||(pathname==='/api/webhooks/sepay'&&request.method==='POST');
            if(!operational){
                try{
                    const target=new URL(request.url);target.pathname=publicCacheBuild?'/api/public-cache/state':'/api/site-visibility/check';target.search='';
                    const status=await env.BACKEND.fetch(new Request(target,{method:'GET'}));
                    const visible=publicCacheBuild?status.status===200&&/^[a-f0-9]{40}$/.test((await status.clone().json()).version):status.status===204;
                    if(!visible){const blocked=status.headers.get('X-5BMath-Maintenance')==='1'?status:maintenanceUnavailable();return request.method==='HEAD'?new Response(null,blocked):blocked;}
                }catch{return maintenanceUnavailable();}
            }
        }
        if(canonicalAliases[pathname]&&['GET','HEAD'].includes(request.method))return new Response(null,{status:308,headers:{Location:canonicalAliases[pathname]+new URL(request.url).search,...headers}});
        const redirected=legacyRedirects[pathname]||legacyRedirects[pathname+'/']||(pathname.startsWith('/ui-review/')?legacyRedirects['/ui-review/']:null);
        if(redirected&&['GET','HEAD'].includes(request.method))return new Response(null,{status:308,headers:{Location:redirected,...headers}});
        if(pathname==='/api/site-visibility/check')return env.BACKEND.fetch(request);
        if (pathname.startsWith('/api/v1/') || pathname.startsWith('/api/staff/') || pathname.startsWith('/api/local-pilot/') || pathname.startsWith('/api/family/') || pathname.startsWith('/api/trial/') || pathname.startsWith('/api/website/') ||
            pathname === '/api/webhooks/sepay' || pathname === '/api/health' || pathname === '/api/grade') {
            if (!env.BACKEND) return Response.json({error:'Backend chưa được kết nối.'}, {status:503,headers});
            try { return await env.BACKEND.fetch(request); }
            catch { return Response.json({error:'Máy chủ đang bận. Em hãy thử lại.'}, {status:503,headers}); }
        }
        if (pathname !== demoPath && pathname !== samplePath) {
            if (pathname.startsWith('/api/database-demo/')) {
                return Response.json({ status: 'not_found' }, { status: 404, headers });
            }
            return env.ASSETS.fetch(request);
        }
        if (request.method !== 'GET' && request.method !== 'HEAD') {
            return new Response(null, { status: 405, headers: { ...headers, Allow: 'GET, HEAD' } });
        }

        let status = 200;
        let payload;
        try {
            if (pathname === samplePath) {
                const report = await env.DB.prepare(sampleQuery).first('report');
                payload = JSON.parse(report);
            } else {
                const count = await env.DB.prepare(
                    "SELECT COUNT(*) AS published_exams FROM exams WHERE status = 'published'"
                ).first('published_exams');
                payload = { status: 'ok', published_exams: count };
            }
        } catch {
            status = 503;
            payload = { status: 'unavailable' };
        }
        if (request.method === 'HEAD') {
            return new Response(null, { status, headers: { ...headers, 'Content-Type': 'application/json' } });
        }
        return Response.json(payload, { status, headers });
    }
};
