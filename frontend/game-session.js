'use strict';
const GameSession=(()=>{
 const browser=typeof document!=='undefined',e=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 let mounted=false,generation=0,current=null,watcher=null,shown=null,admission=null,globalTimer=null,countdownTimer=null,mountProfile=null,pendingGet=null,roomView=null,clockSkew=0,expiryRefresh=null,leaving=null,roomProgress=null,claimVersion=0;
 let livePing=null,liveSocket=null,liveKey='',liveTimer=null,liveLast=0,liveFailures=0,liveProfile=null;
 let transport=null,transportFlight=null;
 const hintKey='5bmath-game-active-v2';
 function hint(){try{const value=JSON.parse(localStorage.getItem(hintKey)||'null');return value&&value.owner===owner()&&value.childId===(PlatformAPI.familyState?.activeProfile?.childId||null)&&Date.now()-value.at<3600000?value:null;}catch{return null;}}
 function keepHint(claim){try{if(claim?.claimId&&!closedStatuses.includes(claim.roomStatus)){localStorage.setItem(hintKey,JSON.stringify({owner:owner(),childId:PlatformAPI.familyState?.activeProfile?.childId||null,claimId:claim.claimId,roomId:claim.roomId,game:claim.game,playMode:claim.playMode,status:claim.roomStatus,at:Date.now()}));}else localStorage.removeItem(hintKey);}catch{}}
 const gameRoute=()=>/\/(?:dau-tri|phong-dau|tran-dau)\/$/.test(location.pathname);
 function claimedRoom(){return current?.claimId&&!(current.game==='duel'&&current.playMode==='bot')?{id:current.roomId,mode:current.game,status:current.roomStatus}:null;}
 function scheduleGlobal(){clearTimeout(globalTimer);globalTimer=null;if(!mounted||document.hidden||(!current&&!hint()))return;globalTimer=setTimeout(async()=>{await refreshGlobal();scheduleGlobal();},30000);}
 const names={duel:'Đấu trí',capture_flag:'Cướp Cờ',animal_race:'Đua Thú',boss:'Boss chung'};
 const inlineSelector='[data-game-session-inline]';
 const inlineViews=new WeakMap();
 const startedStatuses=['preparing','playing','intermission'];
 const closedStatuses=['finished','cancelled','expired','left'];
 const owner=()=>typeof PlatformAPI!=='undefined'?PlatformAPI.snapshot.account?.id:null;
 function childAllowed(){const family=typeof PlatformAPI!=='undefined'?PlatformAPI.familyState:null;return Boolean(owner()&&PlatformAPI.snapshot.authenticated!==false&&(!family||(family.activeProfile?.type==='child'&&family.scope==='child')));}
 function profile(){return {owner:owner(),expectedFamilyContext:PlatformAPI.familyContext,expectedCsrf:PlatformAPI.snapshot.csrf};}
 function sameProfile(value){return Boolean(value&&childAllowed()&&value.owner===owner()&&value.expectedFamilyContext===PlatformAPI.familyContext&&value.expectedCsrf===PlatformAPI.snapshot.csrf);}
 function requestKey(){if(typeof crypto.randomUUID==='function')return crypto.randomUUID();const bytes=crypto.getRandomValues(new Uint8Array(16));return Array.from(bytes,n=>n.toString(16).padStart(2,'0')).join('');}
 async function request(route,body){if(!childAllowed())throw new DOMException('Phiên học sinh đã thay đổi.','AbortError');const context=profile();const result=await PlatformAPI.request(route,body,context);if(!sameProfile(context))throw new DOMException('Phiên tài khoản đã thay đổi.','AbortError');return result;}
 function accept(claim){
  claimVersion++;
  if(current?.claimId!==claim?.claimId)roomProgress=null;
  current=claim||null;keepHint(current);
  if(Number.isFinite(claim?.serverTime))clockSkew=claim.serverTime-Date.now();
  if(!current||current.claimId!==expiryRefresh)expiryRefresh=null;
  if(browser)try{sessionStorage.setItem('5bmath-game-claim',JSON.stringify({owner:owner(),claim:current}));}catch{}
  if(browser&&mounted){show(current);syncLive(roomView||claimedRoom());scheduleGlobal();}
  return current;
 }
 async function get(options={}){
  const summary=Boolean(options.summary);
  if(sameProfile(pendingGet?.profile)&&pendingGet.generation===generation&&pendingGet.claimVersion===claimVersion){
   if(summary&&!pendingGet.summary)return pendingGet.promise;
   if(!summary&&pendingGet.summary){await pendingGet.promise;return get(options);}
  }
  if(sameProfile(pendingGet?.profile)&&pendingGet.generation===generation&&pendingGet.claimVersion===claimVersion&&pendingGet.summary===summary)return pendingGet.promise;
  if(!childAllowed())throw new DOMException('Phiên học sinh đã thay đổi.','AbortError');
  const entry={profile:profile(),generation,claimVersion,summary,promise:null};
  entry.promise=(async()=>{try{const result=await request(summary?'game-claim?view=summary':'game-claim');if(entry.generation!==generation||!sameProfile(entry.profile))throw new DOMException('Phiên đã thay đổi.','AbortError');return entry.claimVersion===claimVersion?accept(result.claim):current;}finally{if(pendingGet===entry)pendingGet=null;}})();pendingGet=entry;return entry.promise;
 }
 function anchor(){let node=document.getElementById('game-session-floating');if(!node){node=document.createElement('aside');node.id='game-session-floating';node.className='game-session-floating';node.setAttribute('role','region');node.setAttribute('aria-label','Phòng đang mở');document.body.append(node);}return node;}
 function sameRoute(claim){if(!claim)return false;const url=new URL(location.href);if(claim.game==='boss')return url.pathname==='/dau-tri/'&&url.searchParams.get('game')==='boss'&&(!url.searchParams.get('room')||url.searchParams.get('room')===String(claim.roomId));if(claim.game!=='duel')return url.pathname==='/dau-tri/'&&url.searchParams.get('game')===claim.game&&url.searchParams.get('room')===String(claim.roomId);if(claim.playMode==='bot'){let b=null;try{b=JSON.parse(sessionStorage.getItem('5bmath-bot-battle')||'null');}catch{}return url.pathname.endsWith('/tran-dau/')&&(url.searchParams.get('bot')===claim.claimId||b?.gameClaimId===claim.claimId);}try{const room=JSON.parse(sessionStorage.getItem('5bmath-room')||'null');return /\/(phong-dau|tran-dau)\/$/.test(url.pathname)&&room?.code===(claim.code||claim.credentials?.code);}catch{return false;}}
 function observedStatus(claim){
  if(!roomView||roomView.owner!==owner()||roomView.mode!==claim.game)return null;
  const sameRoom=roomView.id!=null&&roomView.id===String(claim.roomId);
  const sameDuel=claim.game==='duel'&&roomView.code&&roomView.code===(claim.code||claim.credentials?.code);
  return sameRoom||sameDuel?roomView.status:null;
 }
 function roomPhase(claim){
  if(!claim?.claimId)return null;
  const observed=observedStatus(claim),status=claim.roomStatus;
  const known=roomProgress?.claimId===claim.claimId?roomProgress.phase:null;
  if(known==='closed'||closedStatuses.includes(status)||closedStatuses.includes(observed))return 'closed';
  if(known==='started'||claim.playMode==='bot'||startedStatuses.includes(status)||startedStatuses.includes(observed))return 'started';
  if(status==='waiting'&&claim.roomReady)return 'ready';if(status==='waiting'||status==='challenged')return status;
  return 'unknown';
 }
 function ownWaitingRoom(claim){return claim.roomStatus==='waiting'&&observedStatus(claim)==='waiting'&&sameRoute(claim);}
 function stopLive(){clearInterval(livePing);livePing=null;clearTimeout(liveTimer);liveTimer=null;liveKey='';liveProfile=null;const socket=liveSocket;liveSocket=null;if(socket){socket.onclose=null;socket.close();}}
 function liveReady(game,id){return liveSocket?.readyState===1&&liveKey===game+':'+id&&sameProfile(liveProfile)&&Date.now()-liveLast<75000;}
 function transportReady(room){
  if(transport&&transport.until>Date.now()&&sameProfile(transport.profile))return transport.websocket&&transport.games.includes(room.mode);
  if(!sameProfile(transportFlight?.profile)){
   const entry={profile:profile()};transportFlight=entry;
   const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),6000);
   // Capability is public metadata. A legacy401/404 must not invalidate the
   // learner's authenticated session through the ordinary API error handler.
   void Promise.resolve().then(()=>fetch('/api/v1/games/capabilities',{credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{Accept:'application/json'}})).then(response=>{if(!response.ok)throw Error('Transport capability unavailable');return response.json();}).then(result=>{
    if(!sameProfile(entry.profile))return;
    const valid=result?.version===1&&typeof result.websocket==='boolean'&&Array.isArray(result.games);
    transport={profile:entry.profile,websocket:valid&&result.websocket===true,games:valid?result.games:[],until:Date.now()+(valid?300000:30000)};
   }).catch(()=>{if(sameProfile(entry.profile))transport={profile:entry.profile,websocket:false,games:[],until:Date.now()+30000};}).finally(()=>{
    clearTimeout(timeout);
    if(transportFlight===entry)transportFlight=null;
    if(sameProfile(entry.profile))syncLive(roomView||claimedRoom());
   });
  }
  // Polling continues on its existing schedule until capability is explicit.
  return false;
 }
 function syncLive(room){
  if(!browser||typeof WebSocket==='undefined'||!room?.id||!childAllowed()||document.hidden||['finished','cancelled','expired'].includes(room.status)){stopLive();return;}
  const key=room.mode+':'+room.id;if(liveKey===key&&sameProfile(liveProfile))return;if(!transportReady(room)){stopLive();return;}stopLive();liveKey=key;liveProfile=profile();
  const context=liveProfile,encode=value=>btoa(unescape(encodeURIComponent(value||''))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
  function connect(){
   if(liveKey!==key||!sameProfile(context)||document.hidden)return;
   if(!transportReady(room)){stopLive();return;}
   const url=new URL('/api/v1/games/live',location.origin);url.protocol=location.protocol==='https:'?'wss:':'ws:';url.search=new URLSearchParams({game:room.mode,room:room.id});
   const socket=new WebSocket(url,['5bmath-live','csrf.'+encode(context.expectedCsrf),'ctx.'+encode(context.expectedFamilyContext)]);liveSocket=socket;
   socket.onopen=()=>{if(liveSocket!==socket)return;liveFailures=0;liveLast=Date.now();clearInterval(livePing);livePing=setInterval(()=>{if(liveSocket===socket&&socket.readyState===1&&!document.hidden){if(Date.now()-liveLast>75000){socket.close();return;}socket.send('ping');if(Math.floor(Date.now()/30000)%2===0)socket.send('verify');}},30000);document.dispatchEvent(new CustomEvent('5bmath-game-change',{detail:{game:room.mode,id:String(room.id),resume:true}}));};
   socket.onmessage=event=>{if(liveSocket!==socket||!sameProfile(context))return;liveLast=Date.now();if(event.data==='pong'||event.data==='verified')return;if(mounted&&current&&!sameRoute(current))void get({summary:true}).catch(()=>{});let update;try{update=JSON.parse(event.data);}catch{}document.dispatchEvent(new CustomEvent('5bmath-game-change',{detail:{game:room.mode,id:String(room.id),common:update?.type==='boss-common'?update.common:null}}));};
   socket.onerror=()=>{};
   socket.onclose=()=>{if(liveSocket!==socket)return;clearInterval(livePing);livePing=null;liveSocket=null;if(liveKey!==key||!sameProfile(context))return;liveFailures++;liveTimer=setTimeout(connect,Math.min(30000,1000*2**Math.min(5,liveFailures))+Math.random()*500);};
  }
  connect();
 }
 function reconnect(){if(!mounted||document.hidden||!sameProfile(mountProfile))return;const room=roomView||claimedRoom();stopLive();if(room)syncLive(room);void refreshGlobal();document.dispatchEvent(new CustomEvent('5bmath-game-change',{detail:{resume:true}}));}
 if(browser)window.addEventListener('online',reconnect);
 function setRoomView(room){
  liveLast=Date.now();syncLive(room||claimedRoom());
  roomView=room?{id:room.id==null?null:String(room.id),code:room.code,mode:room.mode,status:room.status,owner:owner()}:null;
  if(browser&&mounted)show(current);
 }
 function inlineMarkup(){return '<section class="game-session-inline" data-game-session-inline hidden></section>';}
 function actionButtons(canResume){return `${canResume?'<button type="button" class="btn dark" data-game-claim-resume>Tiếp tục</button>':''}<button type="button" class="btn outline" data-game-claim-leave>Rời phòng</button>`;}
 function syncInline(message){
  if(!browser)return;
  const phase=mounted&&sameProfile(mountProfile)?roomPhase(current):null;
  const claim=phase==='started'||phase==='unknown'?current:null;
  for(const node of document.querySelectorAll(inlineSelector)){
   if(!claim){
    if(!node.hidden)node.replaceChildren();
    node.hidden=true;
    inlineViews.delete(node);
    continue;
   }
   const title='Trận hiện tại · '+(names[claim.game]||'Trò chơi');
   const canResume=claim.sourceAvailable!==false;
   const human=claim.playMode==='human';
   const signature=JSON.stringify([generation,claim.claimId,title,canResume,human]);
   if(inlineViews.get(node)?.signature!==signature){
    node.innerHTML=`<strong>${e(title)}</strong>${!canResume?'<p>Nguồn câu chưa mở ở địa chỉ này. Em vẫn có thể rời phòng.</p>':''}${human?'<p>Rời trận đã bắt đầu với người được xử lý theo luật bỏ trận.</p>':''}<div class="game-session-inline-actions">${actionButtons(canResume)}</div><p data-game-claim-feedback role="status"></p>`;
    node.setAttribute('aria-label',title);
    inlineViews.set(node,{signature,claimId:claim.claimId,generation});
    node.hidden=false;
   }
   if(message)node.querySelector('[data-game-claim-feedback]').textContent=message;
  }
 }
 function tickCountdown(){if(!mounted||!current||current.roomStatus!=='waiting'||!Number.isFinite(current.waitingExpiresAt))return;const seconds=Math.max(0,Math.ceil((current.waitingExpiresAt-Date.now()-clockSkew)/1000)),node=document.querySelector('[data-game-claim-countdown]');if(node)node.textContent=seconds?Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0'):'Đang xác nhận đóng phòng…';if(!seconds&&expiryRefresh!==current.claimId){expiryRefresh=current.claimId;refreshGlobal();}}
 function hide(){if(browser)document.getElementById('game-session-floating')?.remove();shown=null;}
 function collapsed(claim){try{return sessionStorage.getItem('5bmath-room-minimized:'+owner()+':'+claim.claimId)==='1'||sameRoute(claim)&&sessionStorage.getItem('5bmath-room-minimized:'+owner()+':'+claim.claimId)!=='0';}catch{return sameRoute(claim);}}
 function minimize(value){if(!shown)return;try{sessionStorage.setItem('5bmath-room-minimized:'+owner()+':'+shown.claimId,value?'1':'0');}catch{}show(shown);}
 function show(claim,message){
  if(!browser||!mounted||!sameProfile(mountProfile)){hide();syncInline();return;}
  const phase=roomPhase(claim);
  // Room and occupancy reads can finish out of order. Keep UI progress for this claim.
  if((phase==='started'||phase==='closed')&&current?.claimId===claim.claimId)roomProgress={claimId:claim.claimId,phase};
  syncInline(claim&&current?.claimId===claim.claimId?message:undefined);
  if((phase==='started'||phase==='unknown')&&!sameRoute(claim)){
   shown=claim;const node=anchor(),canResume=claim.sourceAvailable!==false;
   node.dataset.minimized='false';node.innerHTML=`<div class="game-session-heading"><strong>Đang trong trận ${e(names[claim.game]||'Trò chơi')}</strong></div><div class="game-session-details"><div class="actions">${actionButtons(canResume)}</div><p data-game-claim-feedback role="status">${e(message||'')}</p></div>`;return;
  }
  if(!['waiting','challenged','ready'].includes(phase)||ownWaitingRoom(claim)){hide();return;}
  shown=claim;
  const node=anchor(),small=phase==='ready'?false:collapsed(claim),canResume=claim.sourceAvailable!==false;
  node.dataset.minimized=String(small);
  node.innerHTML=`<div class="game-session-heading"><strong>${e(names[claim.game]||'Trò chơi')} · ${phase==='ready'?'Đã đủ bạn · Về phòng để bắt đầu':phase==='waiting'?'Phòng đang chờ':'Phòng đang mở'}</strong><button type="button" class="btn outline" ${small?'data-game-claim-expand':'data-game-claim-minimize'} aria-label="${small?'Mở thông tin phòng':'Thu gọn thông tin phòng'}">${small?'Mở':'Thu gọn'}</button></div>${small?'':`<div class="game-session-details"><p>${e(message||'Tiếp tục phòng hiện có hoặc chủ động rời phòng trước khi đổi trò chơi.')}</p>${!canResume?'<p>Nguồn câu chưa mở ở địa chỉ này. Em vẫn có thể rời phòng.</p>':''}${phase==='waiting'?`${Number.isFinite(claim.waitingExpiresAt)?'<p>Phòng tự đóng sau <strong data-game-claim-countdown role="timer">…</strong></p>':''}<small>Rời phòng chờ không bị tính bỏ trận.</small>`:''}<div class="actions">${actionButtons(canResume)}</div><p data-game-claim-feedback role="status"></p></div>`}`;tickCountdown();
 }
 function conflict(error){const claim=error?.details?.gameClaim||error?.gameClaim||error?.claim;if(error?.status===409||claim){if(claim)accept(claim);show(claim,error?.message||error?.error);return true;}return false;}
 async function resume(claim){
  const latest=await get();
  if(!latest||latest.claimId!==claim.claimId||roomPhase(latest)==='closed'){
   show(latest,'Trạng thái phòng đã thay đổi. Em hãy chọn trận hiện đang mở.');
   return;
  }
  if(latest.sourceAvailable===false)return;
  const url=new URL(latest.resumeUrl,location.origin);
  if(url.origin!==location.origin||!['/dau-tri/','/phong-dau/','/tran-dau/'].includes(url.pathname))throw Error('Đường tiếp tục trận không hợp lệ.');
  if(latest.game==='duel'&&latest.playMode==='human'&&latest.credentials)sessionStorage.setItem('5bmath-room',JSON.stringify(latest.credentials));
  if(latest.game==='duel'&&latest.playMode==='bot'){sessionStorage.removeItem('5bmath-room');sessionStorage.setItem('5bmath-bot-battle',JSON.stringify({...latest.botBattle,gameClaimId:latest.claimId,gameClaimRevision:latest.checkpointRevision}));}
  location.assign(url.href);
 }
 async function leave(claim){if(leaving){if(leaving.claimId===claim.claimId)return leaving.promise;throw Error('Đang rời phòng trước đó. Em hãy chờ một chút.');}const entry={claimId:claim.claimId,generation,promise:null};leaving=entry;entry.promise=(async()=>{try{const result=await request('game-claim',{action:'leave',claimId:claim.claimId});if(entry.generation!==generation||current&&current.claimId!==claim.claimId)return result;accept(result.claim);if(claim.game==='duel'){if(claim.playMode==='bot'){const saved=sessionStorage.getItem('5bmath-bot-battle');if(saved)sessionStorage.setItem('5bmath-bot-battle-backup:'+owner()+':'+claim.claimId,saved);sessionStorage.removeItem('5bmath-bot-battle');}else sessionStorage.removeItem('5bmath-room');}unwatch();return result;}finally{if(leaving===entry)leaving=null;}})();return entry.promise;}
 function unwatch(){if(watcher){watcher.alive=false;clearInterval(watcher.timer);clearTimeout(watcher.saveTimer);watcher=null;}}
 function backupLegacy(){if(!browser)return;const raw=sessionStorage.getItem('5bmath-bot-battle');if(!raw)return;try{if(!JSON.parse(raw).gameClaimId&&!sessionStorage.getItem('5bmath-legacy-bot-backup:'+owner()))sessionStorage.setItem('5bmath-legacy-bot-backup:'+owner(),raw);}catch{}}
 function unmount(){stopLive();generation++;mounted=false;mountProfile=null;clearInterval(globalTimer);clearInterval(countdownTimer);globalTimer=null;countdownTimer=null;unwatch();current=null;roomView=null;roomProgress=null;leaving=null;hide();syncInline();if(browser)try{sessionStorage.removeItem('5bmath-game-claim');}catch{}}
 async function refreshGlobal(){if(!mounted||document.hidden)return null;if(!current&&!hint()&&!gameRoute())return null;if(current&&liveReady(current.game,current.roomId))return current;if(!sameProfile(mountProfile)){unmount();return null;}try{return await get({summary:true});}catch(error){if(error.name!=='AbortError'&&mounted&&shown){const note=document.querySelector('#game-session-floating [data-game-claim-feedback]');if(note)note.innerHTML='Chưa cập nhật được phòng. <button type="button" class="btn outline" data-game-claim-retry>Thử lại</button>';}return null;}}
 async function mount(){try{if(!hint()){const legacy=JSON.parse(sessionStorage.getItem('5bmath-game-claim')||'null');if(legacy?.owner===owner()&&legacy.claim?.claimId)keepHint(legacy.claim);}}catch{}if(!childAllowed()){unmount();return null;}if(mounted&&sameProfile(mountProfile)){show(current);return current;}unmount();mounted=true;mountProfile=profile();backupLegacy();countdownTimer=setInterval(tickCountdown,1000);if(!hint()&&!gameRoute())return null;const value=await refreshGlobal();scheduleGlobal();return value;}
 async function admit(kind,values,send){if(admission?.busy){if(admission.kind===kind)return admission.promise;throw Error('Đang kiểm tra yêu cầu bắt đầu trước đó. Em hãy chờ một chút.');}const key=JSON.stringify(values);if(!admission||admission.kind!==kind||admission.key!==key)admission={kind,key,requestKey:requestKey(),busy:false};const active=admission;active.busy=true;active.promise=(async()=>{try{const result=await send(active.requestKey);if(!result.gameClaim?.claimId)throw Error('Máy chủ chưa xác nhận quyền giữ phòng. Hãy tải lại trang trước khi bắt đầu.');if(result.gameClaim)accept(result.gameClaim);admission=null;return result;}catch(error){if(error.status===409)admission=null;conflict(error);throw error;}finally{active.busy=false;}})();return active.promise;}
 function checkpoint(state){const value={...state};for(const key of ['questions','id','grade','mode','botLevel','gameClaimId','gameClaimRevision'])delete value[key];return value;}
 async function validateBot(state){if(!state?.gameClaimId){const raw=sessionStorage.getItem('5bmath-bot-battle');if(raw&&!sessionStorage.getItem('5bmath-legacy-bot-backup:'+owner()))sessionStorage.setItem('5bmath-legacy-bot-backup:'+owner(),raw);const claim=await get();if(claim){show(claim,'Có một trận đang mở. Phiên luyện Bot cũ không thể tiếp tục với cơ chế phòng mới.');return null;}show(null,'Phiên luyện Bot cũ không thể tiếp tục với cơ chế phòng mới. Dữ liệu cũ đã được giữ lại. Em có thể về sảnh và chủ động bắt đầu lượt mới theo hạn mức hiện có.');return null;}const claim=await get();if(!claim||claim.claimId!==state.gameClaimId||claim.game!=='duel'||claim.playMode!=='bot'||claim.sourceAvailable===false){show(claim,'Phiên luyện này không còn quyền điều khiển phòng. Tiếp tục phòng hiện có để đồng bộ.');return null;}if(claim.checkpointRevision>0&&state.gameClaimRevision!==claim.checkpointRevision){show(claim,'Tiến độ đã được cập nhật ở phiên khác. Tiếp tục trận đang mở để đồng bộ; chưa bắt đầu lượt mới.');return null;}return claim;}
 async function saveBot(claim,state){const result=await request('game-claim',{action:'touch',claimId:claim.claimId,expectedRevision:claim.checkpointRevision,state:checkpoint(state)});return result.claim;}
 function watchBot(claim,{state,onLost,onClaim}){
  unwatch();const initial=JSON.stringify(checkpoint(state()));const value={alive:true,claim,queued:initial,lastSent:initial,busy:false,timer:null,saveTimer:null};watcher=value;
  function schedule(){if(value.alive&&!value.saveTimer)value.saveTimer=setTimeout(()=>{value.saveTimer=null;touch(true);},350);}
  async function touch(withState){
   if(!value.alive||value.busy||document.hidden)return;value.busy=true;
   let sent='';
   try{
    const sending=state();if(!sending)return;
    if(withState)sent=JSON.stringify(checkpoint(sending));
    const next=withState?await saveBot(value.claim,sending):(await request('game-claim',{action:'touch',claimId:value.claim.claimId})).claim;
    if(!value.alive)return;
    if(!next||next.claimId!==value.claim.claimId){onLost(next);return;}
    if(!withState&&next.checkpointRevision!==value.claim.checkpointRevision){onLost(next,new Error('Tiến độ đã được cập nhật ở phiên khác. Tiếp tục trận để đồng bộ.'));return;}
    accept(next);value.claim=next;if(withState)value.lastSent=sent;onClaim?.(next,{checkpoint:withState});
   }catch(error){if(value.alive){conflict(error);onLost(error.details?.gameClaim||null,error);}}
   finally{value.busy=false;if(value.alive&&value.queued&&value.queued!==value.lastSent)schedule();}
  }
  value.flushTouch=()=>touch(true);
  value.timer=setInterval(()=>touch(false),20000);
  value.schedule=state=>{const packed=JSON.stringify(checkpoint(state));if(packed===value.queued||packed===value.lastSent)return;value.queued=packed;schedule();};
  return ()=>{if(watcher===value)unwatch();};
 }
 function changedBot(state){watcher?.schedule(state);}
 async function flushBot(){
  const value=watcher;if(!value?.alive)throw Error('Phiên luyện chưa được đồng bộ.');
  const deadline=Date.now()+20000;
  while(value.alive&&watcher===value){
   if(document.hidden)throw Error('Hãy mở lại trận để tiếp tục đồng bộ.');
   if(!value.busy&&value.queued===value.lastSent)return;
   if(Date.now()>=deadline)throw Error('Mạng đang chậm, chưa xác nhận được câu tiếp theo.');
   if(!value.busy){clearTimeout(value.saveTimer);value.saveTimer=null;await value.flushTouch();}
   else await new Promise(resolve=>setTimeout(resolve,50));
  }
  throw Error('Phiên luyện đã thay đổi. Hãy tiếp tục trận để đồng bộ.');
 }
 async function releaseBot(state,reason){unwatch();if(!state?.gameClaimId)return;try{const result=await request('game-claim',{action:'release',claimId:state.gameClaimId,reason});accept(result.claim);}catch(error){if(error.status===409){const claim=await get();if(claim?.claimId!==state.gameClaimId)return;}throw error;}}
 if(browser){
  window.addEventListener('focus',()=>{if(!current&&!hint())return;if(window.BackgroundWork)window.BackgroundWork.resume('game-claim',()=>refreshGlobal());else void refreshGlobal();});
  window.addEventListener('storage',event=>{if(event.key===hintKey&&mounted){if(hint())void refreshGlobal();else{current=null;stopLive();hide();clearTimeout(globalTimer);}}});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stopLive();else{if(roomView||claimedRoom())syncLive(roomView||claimedRoom());if(current||hint()){if(window.BackgroundWork)window.BackgroundWork.resume('game-claim',()=>refreshGlobal());else void refreshGlobal();scheduleGlobal();}document.dispatchEvent(new CustomEvent('5bmath-game-change',{detail:{resume:true}}));}});
  window.addEventListener('family-access-invalidated',()=>{keepHint(null);unmount();});
  window.addEventListener('family-profile-changed',()=>{keepHint(null);unmount();});
  window.addEventListener('family-guest',()=>{keepHint(null);unmount();});
  window.addEventListener('family-state-updated',()=>{if(mounted&&!sameProfile(mountProfile))unmount();});
  document.addEventListener('click',async event=>{
   if(!(event.target instanceof Element)||!mounted||!sameProfile(mountProfile)||!current)return;
   const section=event.target.closest(inlineSelector+',#game-session-floating');
   if(!section||section.hidden)return;
   const inline=inlineViews.get(section);
   if(inline?inline.generation!==generation||inline.claimId!==current.claimId:section.id!=='game-session-floating'||shown?.claimId!==current.claimId)return;
   if(event.target.closest('[data-game-claim-minimize]')){minimize(true);return;}
   if(event.target.closest('[data-game-claim-expand]')){minimize(false);return;}
   if(event.target.closest('[data-game-claim-retry]')){await refreshGlobal();return;}
   const button=event.target.closest('[data-game-claim-resume],[data-game-claim-leave]');
   if(!button||button.disabled)return;
   const claim=current,profileAtClick=mountProfile,generationAtClick=generation;
   const note=section.querySelector('[data-game-claim-feedback]');
   if(note)note.textContent='';
   button.disabled=true;
   try{
    if(button.hasAttribute('data-game-claim-resume'))await resume(claim);
    else await leave(claim);
   }catch(error){
    if(error.name!=='AbortError'&&generation===generationAtClick&&sameProfile(profileAtClick)&&current?.claimId===claim.claimId&&!conflict(error)){
     const feedback=(inline?section:document.getElementById('game-session-floating'))?.querySelector('[data-game-claim-feedback]');
     if(feedback)feedback.textContent=error.message;
    }
   }finally{if(button.isConnected)button.disabled=false;}
  });
 }
 return {liveReady,accept,get,mount,mountGlobal:mount,unmount,unmountGlobal:unmount,refreshGlobal,requestKey,show,conflict,resume,leave,admit,validateBot,saveBot,watchBot,changedBot,flushBot,releaseBot,unwatch,setRoomView,inlineMarkup,syncInline,get current(){return current;}};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=GameSession;
if(typeof window!=='undefined')window.GameSession=GameSession;
