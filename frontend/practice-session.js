/* One server clock and navigation guard for all practice runners. */
(() => {'use strict';
 let current=null,job=null,timer=null,dialog=null,busy=false,cancelRestore=null;
 const owner=()=>JSON.stringify([PlatformAPI.snapshot.account?.id,PlatformAPI.snapshot.state?.studentId,PlatformAPI.familyContext]);
 const legacyCacheKey=c=>'5bmath-practice-draft:'+c.owner+':'+c.provider+':'+c.id;
 const cacheKey=c=>'5bmath-practice-draft-v2:'+JSON.stringify(JSON.parse(c.owner).slice(0,2))+':'+c.provider+':'+c.id;
 const saveLocal=()=>{if(!current||current.owner!==owner())return;try{localStorage.setItem(cacheKey(current),JSON.stringify({revision:current.exam.revision,answers:current.exam.answers,explanations:current.exam.explanations||{},index:current.exam.index,at:Date.now()}));}catch{}};
 const apply=(c,r)=>{if(current!==c||c.owner!==owner())return;c.heartbeatMs=r.heartbeatIntervalMs===45000?45000:5000;c.presenceIncluded=r.presenceIncluded===true;Object.assign(c.exam,r);if(r.runState==='running'){c.exam.expiresAt=Date.now()+r.remainingMs;c.exam.dueAt=new Date(c.exam.expiresAt).toISOString();}};
 async function clock(action,keepalive=false){const c=current;if(!c||c.owner!==owner())return;const r=await PlatformAPI.request(`practice-sessions/${c.provider}/${c.id}/${action}`,{},{owner:PlatformAPI.snapshot.account?.id,expectedFamilyContext:PlatformAPI.familyContext,expectedCsrf:PlatformAPI.snapshot.csrf,keepalive});apply(c,r);if(action==='resume'||action==='heartbeat')c.lastHeartbeat=Date.now();return r;}
 async function resume(){const c=current;if(!c)return;await c.flush();if(current!==c||c.owner!==owner())return;await clock('resume');try{localStorage.removeItem(cacheKey(c));localStorage.removeItem(legacyCacheKey(c));}catch{}}
 async function pause(){const c=current;if(!c)return;saveLocal();try{await c.flush();if(current===c&&c.owner===owner())await c.persistCursor?.();}finally{if(current===c&&c.owner===owner())await clock('pause',true);}}
 function chooseDraft(c,draft){return new Promise(resolve=>{
  dialog?.remove();dialog=document.createElement('dialog');dialog.className='practice-leave-dialog';dialog.setAttribute('aria-label','Đối chiếu bản nháp');
  const h=document.createElement('h2');h.textContent='Có hai bản nháp khác nhau';const p=document.createElement('p');p.textContent='Em đối chiếu đáp án trước khi chọn bản muốn giữ. Thời gian được giữ theo máy chủ.';const list=document.createElement('div');list.style.maxHeight='40vh';list.style.overflow='auto';
  for(const key of new Set([...Object.keys(c.exam.answers||{}),...Object.keys(draft.answers||{})])){const a=c.exam.answers?.[key]||'',b=draft.answers?.[key]||'';if(a===b)continue;const row=document.createElement('p');row.textContent=`Câu ${c.provider==='school'?Number(key)+1:key} · Máy chủ: ${a||'Chưa trả lời'} · Thiết bị: ${b||'Chưa trả lời'}`;list.append(row);}
  const actions=document.createElement('div');actions.className='actions';const settle=value=>{cancelRestore=null;dialog?.close();dialog?.remove();dialog=null;resolve(value);};cancelRestore=()=>settle(false);
  for(const [label,restore] of [['Giữ bản máy chủ',false],['Khôi phục bản trên thiết bị',true]]){const button=document.createElement('button');button.className='btn outline';button.textContent=label;button.onclick=()=>{if(restore&&current===c&&c.owner===owner()){c.recover?.(draft);c.recovered=true;}settle(true);};actions.append(button);}
  dialog.addEventListener('cancel',e=>{e.preventDefault();settle(false);});dialog.append(h,p,list,actions);document.body.append(dialog);dialog.showModal();
 });}
 async function start(c){
  if(current?.id===c.id&&current.provider===c.provider&&current.owner===owner()){Object.assign(current,c);return job;}
  finish();current={...c,owner:owner()};const bound=current;
  job=(async()=>{let draft;try{draft=JSON.parse(localStorage.getItem(cacheKey(bound))||localStorage.getItem(legacyCacheKey(bound))||'null');}catch{}
   const school=c.provider==='school',valid=draft&&Number.isInteger(draft.revision)&&Number.isInteger(draft.index)&&draft.index>=0&&draft.index<(c.exam.questions?.length||Infinity)&&draft.answers&&typeof draft.answers==='object'&&(school?Array.isArray(draft.answers)&&draft.answers.length===c.exam.answers.length:!Array.isArray(draft.answers))&&Object.values(draft.answers).every(value=>typeof value==='string')&&(!draft.explanations||typeof draft.explanations==='object'&&!Array.isArray(draft.explanations)&&Object.values(draft.explanations).every(v=>typeof v==='string'&&v.length<=20000));
   const answersChanged=valid&&(JSON.stringify(draft.answers)!==JSON.stringify(c.exam.answers)||JSON.stringify(draft.explanations||{})!==JSON.stringify(c.exam.explanations||{})),positionChanged=valid&&draft.index!==(c.exam.index||0);
   if(valid&&(answersChanged||positionChanged)&&draft.revision===c.exam.revision&&c.recover){c.recover(draft);bound.recovered=true;}
   else if(valid&&answersChanged){if(!await chooseDraft(bound,draft))return;}
   if(current===bound){await resume();if(current===bound&&bound.recovered){await bound.persistCursor?.();bound.recovered=false;bound.onRecovered?.();}}
  })().catch(error=>{if(current===bound){bound.exam.runState='paused';notice('Bài đang lưu nháp. '+error.message);}});
  timer=setInterval(async()=>{if(busy||!current||document.hidden||current.exam.runState==='paused'||Date.now()-(current.lastHeartbeat||0)<(current.heartbeatMs||5000))return;current.lastHeartbeat=Date.now();busy=true;try{const r=await clock('heartbeat');if(r?.runState==='paused')show(null);}catch{saveLocal();current.exam.runState='paused';show(null);}finally{busy=false;}},5000);
  return job;
 }
 function notice(text){let p=document.querySelector('[data-practice-session-status]');if(!p){p=document.createElement('p');p.dataset.practiceSessionStatus='';p.setAttribute('role','status');(document.querySelector('#question-pane')||document.querySelector('#learning-app')||document.body).prepend(p);}p.textContent=text;}
 function finish(){cancelRestore?.();clearInterval(timer);timer=null;current=null;job=null;dialog?.remove();dialog=null;}
 function show(href,options={}){
  if(!current||dialog?.open)return;saveLocal();dialog?.remove();dialog=document.createElement('dialog');dialog.className='practice-leave-dialog';dialog.setAttribute('aria-label','Đề đang làm dở');
  const h=document.createElement('h2');h.textContent=options.chooseExam?'Chọn đề khác?':'Em đang làm dở một đề';const p=document.createElement('p');p.textContent=options.chooseExam?'Lưu nháp bài hiện tại để chọn đề khác?':current.title;
  const remaining=current.exam.runState==='paused'?current.exam.remainingMs:Math.max(0,(current.exam.expiresAt||new Date(current.exam.dueAt).getTime())-Date.now());const t=document.createElement('p');t.textContent='Thời gian còn lại: '+Math.floor(remaining/60000)+' phút '+Math.floor(remaining/1000%60)+' giây';
  const message=document.createElement('p');message.setAttribute('role','status');const actions=document.createElement('div');actions.className='actions';
  for(const [label,action] of [[options.chooseExam?'Hủy bỏ':'Làm tiếp',async()=>{if(!options.chooseExam)await resume();else if(current?.exam.runState==='paused')await clock('resume');dialog.close();}],[options.chooseExam?'Đồng ý':'Lưu nháp',async()=>{await pause();dialog.close();finish();location.assign(href||'/thi-thu/');}]]){const b=document.createElement('button');b.type='button';b.className='btn '+((options.chooseExam?label==='Đồng ý':label==='Làm tiếp')?'dark':'outline');b.textContent=label;b.onclick=async()=>{const controls=[...actions.querySelectorAll('button')];controls.forEach(c=>c.disabled=true);try{await action();}catch(error){message.textContent=error.message;}finally{controls.forEach(c=>c.disabled=false);}};actions.append(b);}
  dialog.append(h,p,t,message,actions);dialog.addEventListener('cancel',e=>{e.preventDefault();actions.firstElementChild.click();});document.body.append(dialog);dialog.showModal();
 }
 document.addEventListener('click',e=>{const a=e.target.closest?.('a[href]');if(!current||!a||a.target==='_blank'||a.hasAttribute('download')||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button)return;const url=new URL(a.href,location.href);if(url.pathname===location.pathname&&url.search===location.search&&url.hash===location.hash)return;e.preventDefault();e.stopImmediatePropagation();show(a.href);},true);
 function background(){const c=current;if(!c||c.owner!==owner())return;saveLocal();if(c.exam.runState==='paused')return;c.exam.runState='paused';clock('pause',true).catch(()=>{});c.flush({keepalive:true}).catch(()=>notice('Chưa kết nối được. Bài nháp đang được giữ trên thiết bị.'));}
 window.addEventListener('pagehide',background);window.addEventListener('offline',background);
 document.addEventListener('visibilitychange',()=>{if(document.hidden)background();else if(current&&current.exam.runState==='paused')show(null);});
 window.addEventListener('online',()=>{if(current&&current.exam.runState==='paused')show(null);});
 for(const event of ['family-access-invalidated','family-guest','family-profile-changed'])window.addEventListener(event,finish);
 window.PracticeSession={start,finish,backup:saveLocal,pause,resume,guard:show,get active(){return Boolean(current&&current.owner===owner()&&current.presenceIncluded&&current.exam.runState==='running');}};
})();
