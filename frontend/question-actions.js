/* Owned review actions. Wallet mutations always use the server quote and receipt. */
(()=>{'use strict';
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const state=()=>{const family=window.FamilyProfiles?.state||(typeof PlatformAPI!=='undefined'?PlatformAPI.familyState:null);if(family?.authenticated)return family;const snapshot=typeof PlatformAPI!=='undefined'?PlatformAPI.snapshot:null;return snapshot?.authenticated&&!snapshot.familyParent?{authenticated:true,activeProfile:{type:'child'},selectedChildId:snapshot.account?.id,context:PlatformAPI.familyContext||'',csrf:snapshot.csrf}:family;},signature=()=>JSON.stringify([state()?.context,state()?.selectedChildId]);
 let dialog=null,historyObservers=[],noticeTicket=0;
 async function request(path,body){
  const before=signature(),family=state();
  if(!family?.authenticated||family.activeProfile?.type!=='child')throw Error('Em hãy chọn hồ sơ học sinh để tiếp tục.');
  if(body===undefined&&typeof PlatformAPI!=='undefined'){const initial=PlatformAPI.takeInitialRead?.(path);if(initial!==null&&initial!==undefined)return initial;}
  const r=await fetch('/api/v1/'+path,{credentials:'same-origin',cache:'no-store',method:body===undefined?'GET':'POST',headers:{'X-Family-Context':family.context,...(body===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':family.csrf})},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(20000)});
  const data=await r.json();if(signature()!==before)throw new DOMException('Hồ sơ đã thay đổi.','AbortError');
  if(!r.ok){const e=new Error(data.error||'Chưa thể hoàn tất. Em thử lại nhé.');e.status=r.status;throw e;}return data;
 }
 function markup(reference,q={}){
  if(reference.provider==='sgk'&&q.revision)reference={...reference,revision:q.revision};
  const free=reference.provider==='sgk'||/^sgk-/i.test(q.contentKey||'')||/\bfree\b|miễn phí/i.test(q.sourceLabel||'');
  const eligible=!free&&['+1','+2','+3','+3+'].includes(String(q.practiceLevel))&&Boolean(q.dictionaryTypeCode||q.topicKey);
  return `<div class="question-review-actions" data-question-reference="${esc(JSON.stringify(reference))}"><button type="button" class="btn outline" data-question-action="report">Báo cáo</button>${eligible||reference.provider==='lookup'?`<button type="button" class="btn dark" data-question-action="practice" ${eligible?'':'hidden'}>Luyện thêm dạng này</button>`:''}</div>`;
 }
 function message(title,text){const body=modal(title);body.innerHTML='<p>'+esc(text)+'</p><button type="button" class="btn outline" data-message-close>Đóng</button>';body.querySelector('button').onclick=()=>dialog.close();}

 function modal(title){
  dialog?.close();dialog?.remove();dialog=document.createElement('dialog');dialog.className='question-action-dialog';dialog.innerHTML=`<form method="dialog"><button class="question-dialog-close" aria-label="Đóng" value="cancel">×</button></form><h2>${esc(title)}</h2><div data-question-dialog-body></div>`;document.body.append(dialog);dialog.showModal();return dialog.querySelector('[data-question-dialog-body]');
 }
 async function open(action,reference){
  const owner=signature(),body=modal(action==='report'?'Báo cáo câu hỏi':'Luyện thêm dạng này'),valid=()=>body.isConnected&&owner===signature();body.innerHTML='<p role="status">Đang kiểm tra câu hỏi…</p>';
  try{
   const context=await request('question-feedback/context',{reference});if(!valid())return;
   if(action==='report'){
    if(context.report){body.innerHTML=`<p>Em đã gửi báo cáo #${context.report.id}. Kết quả sẽ có trong Thông báo ở tab Cá Nhân.</p>`;return;}
    body.innerHTML='<form data-report-form><label class="field"><span>Nội dung cần kiểm tra</span><textarea name="reason" rows="5" minlength="3" maxlength="2000" required placeholder="Em thấy đề bài, đáp án hoặc lời giải có vấn đề gì?"></textarea></label><p data-status role="status"></p><div class="actions"><button type="button" class="btn outline" data-close>Hủy bỏ</button><button class="btn dark" type="submit">Gửi báo cáo</button></div></form>';
    body.querySelector('[data-close]').onclick=()=>dialog.close();const form=body.querySelector('form');form.onsubmit=async e=>{e.preventDefault();const b=form.querySelector('[type=submit]');b.disabled=true;try{const r=await request('question-feedback/reports',{reference,reason:new FormData(form).get('reason')});if(valid())body.innerHTML=`<p role="status">Đã gửi báo cáo #${r.report.id}. Em sẽ nhận được phản hồi trong Thông báo ở tab Cá Nhân.</p>`;}catch(error){if(valid()){form.querySelector('[data-status]').textContent=error.message;b.disabled=false;}}};return;
   }
   if(!context.canPractice){body.innerHTML='<p>'+esc(context.reason||'Chưa có câu CĐNC mới đúng dạng này trong quyền học hiện tại của em.')+'</p>';return;}
   body.innerHTML=`<p><strong>${esc(context.topicTitle)}</strong></p><form data-followup-form><label class="field"><span>Số câu muốn xuất</span><input name="count" type="number" min="1" max="${Math.min(100,context.availableCount||100)}" value="${Math.min(3,context.availableCount||3)}" required inputmode="numeric"></label><p data-quote role="status">Đang kiểm tra ví…</p><p data-status role="alert"></p><div class="actions"><button class="btn outline" type="button" data-close>Hủy bỏ</button><button class="btn dark" type="submit" disabled>Đồng ý</button></div></form>`;
   const form=body.querySelector('form'),count=form.elements.count,agree=form.querySelector('[type=submit]');let quote=null,ticket=0,pending=null,busy=false;
   const criteria=()=>({kind:context.kind,count:Number(count.value),topic:context.topic,...(context.level?{level:context.level}:{}),...(context.focus?{focus:context.focus}:{})});
   async function preview(){const t=++ticket;quote=null;agree.disabled=true;try{if(!count.checkValidity())throw Error('Chọn số câu từ 1 đến 100.');const r=await request('practice-wallet-quote',{target:'practice-exports',criteria:criteria()});if(!valid()||t!==ticket)return;quote=r.quote;form.querySelector('[data-quote]').textContent=`${quote.label}: ${quote.balance} ${quote.unit}. Sử dụng ${quote.quantity} ${quote.unit}, còn ${quote.remaining} ${quote.unit}.`;agree.disabled=false;}catch(error){if(valid()&&t===ticket)form.querySelector('[data-quote]').textContent=error.message;}}
   count.oninput=()=>{if(busy)return;pending=null;void preview();};body.querySelector('[data-close]').onclick=()=>dialog.close();
   form.onsubmit=async e=>{e.preventDefault();if(!quote||busy||!valid())return;busy=true;agree.disabled=true;count.disabled=true;try{if(!pending){const checked=await request('practice-export-check',{target:'practice-exports',criteria:criteria()});if(JSON.stringify(Object.entries(checked.quote).sort())!==JSON.stringify(Object.entries(quote).sort())){const error=new Error('Số dư vừa thay đổi. Em hãy kiểm tra ví và xác nhận lại.');error.status=409;throw error;}pending={...criteria(),requestKey:crypto.randomUUID(),walletConfirmation:quote};}const r=await request('practice-exports',pending);if(valid())location.assign('/lam-de/?id='+encodeURIComponent(r.exam.id));}catch(error){if(valid()){form.querySelector('[data-status]').textContent=error.message;if(error.status===409||error.status===402){pending=null;await preview();}else agree.disabled=false;}}finally{busy=false;count.disabled=false;}};await preview();
  }catch(error){if(valid())body.innerHTML=`<p role="alert">${esc(error.message)}</p>`;}
 }
 async function refreshNotices(){
  document.querySelector('#question-notice-bell')?.remove();
  const root=document.querySelector('#account-notifications');if(root&&!root.querySelector('[data-question-notices]'))void mountPersonalNotices(root);
 }
 async function mountPersonalNotices(root){
  if(!root?.isConnected||!state()?.authenticated||state()?.activeProfile?.type!=='child')return;
  root.querySelector('[data-question-notices]')?.remove();const panel=document.createElement('section');panel.dataset.questionNotices='';root.append(panel);const owner=signature();let cursor='',loading=false;const valid=()=>panel.isConnected&&owner===signature();
  panel.innerHTML='<h3>Phản hồi báo cáo câu hỏi</h3><p role="status" data-feedback-status>Đang tải…</p><div data-feedback-list></div><button type="button" class="btn outline" data-feedback-more hidden>Xem thêm</button>';
  async function load(){if(loading||!valid())return;loading=true;try{const r=await request('question-feedback/notices'+(cursor?'?cursor='+encodeURIComponent(cursor):''));if(!valid())return;panel.querySelector('[data-feedback-status]').textContent=r.unread?`${r.unread} phản hồi chưa đọc`:'';const list=panel.querySelector('[data-feedback-list]');
   for(const n of r.items){const article=document.createElement('article');article.className='account-notification '+(n.read_at?'is-read':'is-unread');article.innerHTML=`<div><h4>Phản hồi từ quản trị viên</h4><small>${esc(new Date(n.created_at).toLocaleString('vi-VN'))} · <span data-feedback-read>${n.read_at?'Đã đọc':'Chưa đọc'}</span></small><p data-feedback-body hidden>${esc(n.message)}</p>${n.can_claim?`<button type="button" class="btn dark" data-feedback-claim ${n.claimed_at?'disabled':''}>${n.claimed_at?'Đã nhận':'Nhận 1 câu'}</button>`:''}<p data-feedback-result role="status"></p></div><button type="button" class="btn outline" data-feedback-open>Xem</button>`;
    article.querySelector('[data-feedback-open]').onclick=async()=>{article.querySelector('[data-feedback-body]').hidden=false;try{await request('question-feedback/notices/'+n.id+'/read',{});if(!valid())return;article.querySelector('[data-feedback-read]').textContent='Đã đọc';article.classList.replace('is-unread','is-read');}catch(error){if(valid())article.querySelector('[data-feedback-result]').textContent=error.message;}};
    const claim=article.querySelector('[data-feedback-claim]');if(claim)claim.onclick=async()=>{claim.disabled=true;try{const r=await request('question-feedback/notices/'+n.id+'/claim',{});if(!valid())return;claim.textContent='Đã nhận';article.querySelector('[data-feedback-result]').textContent='Đã cộng 1 câu vào đúng ví của em.';dispatchEvent(new CustomEvent('question-wallet-updated',{detail:r}));}catch(error){if(valid()){claim.disabled=false;article.querySelector('[data-feedback-result]').textContent=error.message;}}};list.append(article);
   }cursor=r.nextCursor;panel.querySelector('[data-feedback-more]').hidden=!cursor;if(!list.children.length)panel.querySelector('[data-feedback-status]').textContent='Em chưa có phản hồi báo cáo câu hỏi.';
  }catch(error){if(valid())panel.querySelector('[data-feedback-status]').textContent='Chưa tải được phản hồi. '+error.message;}finally{loading=false;}}
  panel.querySelector('[data-feedback-more]').onclick=()=>void load();await load();
 }
 function unmount(){historyObservers.forEach(o=>o.disconnect());historyObservers=[];}
 async function hydrate(root){for(const box of root.querySelectorAll('[data-question-reference]')){const reference=JSON.parse(box.dataset.questionReference);if(reference.provider!=='lookup')continue;try{const c=await request('question-feedback/context',{reference});if(!box.isConnected)return;const button=box.querySelector('[data-question-action="practice"]');if(button){button.hidden=!c.practiceEligible;button.disabled=false;}}catch{}}}
 let followupHandled='';
 function resumeFollowup(){
  const raw=new URLSearchParams(location.search).get('followup');if(!raw||!state()?.authenticated||state()?.activeProfile?.type!=='child')return;
  const owner=signature()+':'+raw;if(followupHandled===owner)return;followupHandled=owner;
  try{const ref=JSON.parse(raw);if(ref.provider!=='school')return;const u=new URL(location.href);u.searchParams.delete('followup');history.replaceState(null,'',u);void open('practice',ref);}catch{}
 }
 const historyIcons={clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M12 7v5l3 2',arrow:'M4 12h15m-6-6 6 6-6 6',chevron:'m9 6 6 6-6 6'};
 const historyIcon=kind=>`<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${historyIcons[kind]}"/></svg>`;
 function historyTitle(item){
   if(item.provider!=='school')return item.title;
   const parts=String(item.title).split(' - ');
   if(parts.length>1&&/-[A-F0-9]{6,}$/i.test(parts.at(-1)))parts.pop();
   return parts.join(' - ');
 }
 function historyCard(item,owner){
   const title=historyTitle(item);
   const href=item.provider==='school'?'/de-theo-truong/#'+encodeURIComponent(item.id):(item.submitted?'/ket-qua-thi/':'/lam-de/')+'?id='+encodeURIComponent(item.id),a=document.createElement('a');
   a.className='practice-exam-card list-row '+(item.submitted?'layout-completed-card':'layout-pending-card');a.href=href;a.dataset.practiceConfirm=item.submitted?'review':'resume';a.dataset.examTitle=title;
   if(item.submitted){
     const score=item.score===null?esc(item.aiStatus?.label||'Chưa có điểm'):esc(item.score.toLocaleString('vi-VN',{minimumFractionDigits:0,maximumFractionDigits:2}));
     a.innerHTML=`<strong class="practice-history-score layout-history-score ${item.score===null?'is-ungraded':item.perfect?'is-perfect':''}">${score}</strong><div class="layout-history-title"><strong>${esc(title)}</strong><small>${esc(new Date(item.time).toLocaleDateString('vi-VN'))}</small></div><span class="layout-history-arrow">${historyIcon('chevron')}</span>`;
   }else{
     const seconds=Math.floor(Math.max(0,item.remainingMs||0)/1000),remaining=Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
     a.innerHTML=`<span class="layout-history-clock">${historyIcon('clock')}</span><div class="layout-history-title"><strong>${esc(title)}</strong><small>${esc(item.answeredCount||0)}/${esc(item.totalQuestions||0)} câu đã làm</small></div><span class="layout-history-time">${historyIcon('clock')} Còn ${remaining}</span><span class="layout-history-arrow">${historyIcon('arrow')}</span>`;
   }
   a.onclick=e=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;e.preventDefault();const d=modal(item.submitted?'Xem lại đề':'Làm tiếp đề');d.innerHTML=`<p>${esc(title)}</p><div class="actions"><button type="button" class="btn outline" data-no>Hủy bỏ</button><button type="button" class="btn dark" data-yes>Đồng ý</button></div>`;d.querySelector('[data-no]').onclick=()=>dialog.close();d.querySelector('[data-yes]').onclick=()=>{if(owner===signature())location.assign(href);};};return a;
 }
 async function loadHistory(){
   queueMicrotask(resumeFollowup);unmount();const owner=signature();
   for(const status of ['pending','completed']){
     const box=document.querySelector('#question-history-'+status);if(!box)continue;const completed=status==='completed',expand=document.querySelector(completed?'#practice-history-expand':'#practice-pending-expand');
     let cursor='',loading=false,ended=false,expanded=false;const seen=new Set();
     box.innerHTML='<div data-history-list></div><button type="button" class="btn outline" data-history-next>Đang tải…</button>';
     const list=box.querySelector('[data-history-list]'),next=box.querySelector('[data-history-next]');
     const valid=()=>box.isConnected&&owner===signature();
     async function more(){
       if(loading||ended||!valid())return;loading=true;next.disabled=true;if(expand)expand.disabled=true;
       try{
         const params=new URLSearchParams({status,limit:expanded?'12':'3'});if(completed)params.set('order','recent');if(cursor)params.set('cursor',cursor);
         const result=await request('practice-history?'+params);if(!valid())return;
         for(const item of result.items){const key=item.provider+':'+item.id;if(seen.has(key))continue;seen.add(key);list.append(historyCard(item,owner));}
         cursor=result.nextCursor;ended=!cursor;
         if(!list.children.length)list.innerHTML='<p>Chưa có đề trong danh sách này.</p>';
         if(expand)expand.hidden=ended&&!expanded;next.hidden=ended||!expanded;next.textContent='Xem thêm';
         if(!completed){const section=box.closest('#practice-pending');if(section)section.hidden=!seen.size;}
       }catch(error){if(valid()){next.textContent='Thử tải lại';next.hidden=false;}}finally{loading=false;next.disabled=false;if(expand)expand.disabled=false;}
     }
     next.onclick=()=>void more();
     if(expand)expand.onclick=()=>{
       if(loading)return;
       if(expanded){expanded=false;expand.setAttribute('aria-expanded','false');expand.childNodes[0].textContent='Xem tất cả ';list.replaceChildren();seen.clear();cursor='';ended=false;void more();return;}
       expanded=true;expand.setAttribute('aria-expanded','true');expand.childNodes[0].textContent='Thu gọn ';void more();
     };
     void more();
   }
 }
 document.addEventListener('click',e=>{const b=e.target.closest('[data-question-action]');if(!b)return;const reference=JSON.parse(b.closest('[data-question-reference]').dataset.questionReference);void open(b.dataset.questionAction,reference);});
 addEventListener('family-profile-changed',()=>{dialog?.close();document.querySelector('#question-notice-bell')?.remove();unmount();});addEventListener('family-guest',()=>{dialog?.close();document.querySelector('#question-notice-bell')?.remove();unmount();});
 window.QuestionActions={markup,open,message,refreshNotices,mountPersonalNotices,loadHistory,unmount,hydrate};

})();
