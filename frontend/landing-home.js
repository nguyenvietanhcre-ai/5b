/* Standalone design preview. All quiz and preview actions are local DOM work. */
(()=>{'use strict';
const scriptRoot=new URL('./',document.currentScript.src),rootPath=scriptRoot.pathname;
const local=p=>rootPath+p.replace(/^\//,'');
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)],escape=v=>String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const arrow='<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6"/></svg>';
const questions=[
 {text:'Một quyển sách giá 80.000 đồng được giảm 25%. Giá sau giảm là bao nhiêu?',choices:['20.000 đồng','55.000 đồng','60.000 đồng','100.000 đồng'],correct:2,steps:['25% = ¼, nên tiền giảm bằng một phần tư giá ban đầu.','Tiền được giảm: 80.000 : 4 = 20.000 (đồng).','Giá sau giảm: 80.000 − 20.000 = 60.000 (đồng).']},
 {text:'Tính: ¾ + ⅛ = ?',choices:['4/12','7/8','4/8','6/8'],correct:1,steps:['Quy đồng mẫu số: ¾ = 6/8.','Cộng hai phân số: 6/8 + 1/8 = 7/8.','Đáp số: 7/8. Khi cộng, giữ nguyên mẫu số chung.']},
 {text:'Hình chữ nhật có chu vi 54 cm, chiều dài 18 cm. Diện tích là bao nhiêu?',choices:['81 cm²','162 cm²','324 cm²','486 cm²'],correct:1,steps:['Nửa chu vi: 54 : 2 = 27 (cm).','Chiều rộng: 27 − 18 = 9 (cm).','Diện tích: 18 × 9 = 162 (cm²).']}
];
let questionIndex=0,answered=false;
function drawQuestion(){const q=questions[questionIndex];answered=false;$('#quiz-question').textContent=q.text;$('#quiz-counter').textContent='Câu '+(questionIndex+1)+' / 3';$$('.quiz-progress i').forEach((n,i)=>n.classList.toggle('current',i===questionIndex));$('#quiz-options').innerHTML=q.choices.map((text,i)=>'<button class="answer-option" type="button" data-answer="'+i+'" aria-pressed="false"><span class="answer-letter">'+String.fromCharCode(65+i)+'</span>'+escape(text)+'</button>').join('');$('#quiz-feedback').hidden=true;$('#quiz-feedback').replaceChildren();}
$('#quiz-options').addEventListener('click',event=>{const button=event.target.closest('[data-answer]');if(!button||answered)return;answered=true;const selected=Number(button.dataset.answer),q=questions[questionIndex],correct=selected===q.correct;$$('[data-answer]').forEach(b=>{const n=Number(b.dataset.answer);b.disabled=true;b.setAttribute('aria-pressed',String(n===selected));b.classList.toggle('is-correct',n===q.correct);b.classList.toggle('is-wrong',n===selected&&!correct);});const feedback=$('#quiz-feedback');feedback.hidden=false;feedback.innerHTML='<h3 class="'+(correct?'':'wrong')+'">'+(correct?'✓ Chính xác! Con làm tốt lắm.':'Mình cùng xem lại cách làm nhé!')+'</h3><ol class="solution-steps">'+q.steps.map((s,i)=>'<li><b>'+(i+1)+'</b><span>'+escape(s)+'</span></li>').join('')+'</ol><div class="feedback-actions"><button type="button" class="btn primary small" id="next-question">Thử câu tiếp theo '+arrow+'</button><a class="text-link" href="/gia-dinh/?mode=register">Luyện tập thêm miễn phí '+arrow+'</a></div>';$('#next-question').onclick=()=>{questionIndex=(questionIndex+1)%questions.length;drawQuestion();$('#quiz-options button').focus({preventScroll:true});};});
const menu=$('#primary-nav'),menuButton=$('#menu-toggle');
function closeMenu(){menu.classList.remove('open');menuButton.setAttribute('aria-expanded','false');menuButton.setAttribute('aria-label','Mở menu');}
menuButton.onclick=()=>{const open=!menu.classList.contains('open');menu.classList.toggle('open',open);menuButton.setAttribute('aria-expanded',String(open));menuButton.setAttribute('aria-label',open?'Đóng menu':'Mở menu');};
menu.addEventListener('click',e=>{if(e.target.closest('a'))closeMenu();});document.addEventListener('keydown',e=>{if(e.key==='Escape'&&menu.classList.contains('open')){closeMenu();menuButton.focus();}});document.addEventListener('click',e=>{if(!e.target.closest('.page-header'))closeMenu();});
function selectTab(name,focus=false){if(!$$('[data-tab]').some(t=>t.dataset.tab===name))return;$$('[data-tab]').forEach(t=>{const active=t.dataset.tab===name;t.setAttribute('aria-selected',String(active));t.tabIndex=active?0:-1;if(focus&&active)t.focus();});$$('[data-panel]').forEach(p=>p.hidden=p.dataset.panel!==name);}
$$('[data-tab]').forEach(t=>{t.onclick=()=>selectTab(t.dataset.tab);t.onkeydown=e=>{const tabs=$$('[data-tab]'),i=tabs.indexOf(t);let next;if(e.key==='ArrowRight')next=(i+1)%tabs.length;if(e.key==='ArrowLeft')next=(i+tabs.length-1)%tabs.length;if(e.key==='Home')next=0;if(e.key==='End')next=tabs.length-1;if(next!==undefined){e.preventDefault();selectTab(tabs[next].dataset.tab,true);}};});
$$('[data-preview]').forEach(b=>b.addEventListener('click',e=>{if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();selectTab(b.dataset.preview);$('#xem-truoc').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});}));selectTab('practice');
const dialog=$('#demo-dialog'),dialogBody=$('#dialog-body');
function showDialog(title,body){$('#dialog-title').textContent=title;dialogBody.innerHTML=body;dialog.showModal();}dialog.querySelector('.dialog-close').onclick=()=>dialog.close();dialog.addEventListener('click',e=>{if(e.target!==dialog)return;const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();});
$('#sample-check').onclick=()=>{const raw=$('#sample-answer').value.trim().replace(',','.');$('#sample-result').textContent=!raw?'Con nhập đáp số trước nhé.':Number(raw)===40?'Chính xác! 25% của 160 là 40.':'Cùng thử lại: 25% = ¼, nên lấy 160 : 4 nhé.';};$('#sample-answer').addEventListener('keydown',e=>{if(e.key==='Enter'){$('#sample-check').click();e.preventDefault();}});
$('#export-demo').onclick=()=>showDialog('Xem trước bản đề · '+$('#school-choice').value,'<p>Đây là 3 câu minh họa thao tác xem đề. Câu hỏi không đại diện cho ma trận đề thật của trường; thao tác xem trước không sử dụng ví.</p>'+questions.map((q,i)=>'<article class="dialog-example"><h3>Câu '+(i+1)+'. '+escape(q.text)+'</h3><p>'+q.choices.map((x,n)=>String.fromCharCode(65+n)+'. '+escape(x)).join(' · ')+'</p></article>').join('')+'<div class="dialog-actions"><a class="btn primary" href="/thi-thu/">Mở màn Luyện tập '+arrow+'</a></div>');
$$('[data-video]').forEach((b,i)=>b.onclick=()=>location.assign(local(i===0?'hoc-theo-tuan/':i===1?'chuyen-de/':'chuyen-de/?tab=cau-phan-loai')));
let authEpoch=0,authFlight=null,currentFamily=null,currentDestination=local('gia-dinh/');
const baseLinks=()=>$$('a[href^="/"]').forEach(a=>{if(rootPath!=='/'&&!a.getAttribute('href').startsWith(rootPath))a.setAttribute('href',local(a.getAttribute('href')));});baseLinks();
function renderAuth(member,destination){currentDestination=destination||local('gia-dinh/');$$('[data-auth-cta]').forEach(a=>{a.innerHTML=escape(member?'Vào góc học tập':a.dataset.guestLabel)+' '+arrow;a.href=member?currentDestination:local('gia-dinh/?mode=register');});$$('[data-login]').forEach(a=>a.hidden=member);const host=$('[data-home-profile-menu]');if(!member){host.hidden=true;host.replaceChildren();currentFamily=null;}else if(currentFamily&&window.FamilyProfiles){host.hidden=false;host.setAttribute('data-family-profile-menu','');window.FamilyProfiles.mount(host);}}
function asset(file){return new URL(file,scriptRoot).href;}
function script(file){return new Promise((resolve,reject)=>{const el=document.createElement('script');el.src=asset(file);el.onload=resolve;el.onerror=()=>reject(Error('Chưa tải được phần chọn hồ sơ.'));document.head.append(el);});}
let profileAssets;
function loadProfiles(){return profileAssets||=(async()=>{for(const css of ['family-profiles.css']){const el=document.createElement('link');el.rel='stylesheet';el.href=asset(css);document.head.append(el);}if(!window.SharedRequests)await script('shared-requests.js');if(!window.UIControls)await script('ui-controls.js');if(!window.FamilyProfiles)await script('family-profiles.js');})();}
async function identity(path){const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);try{const r=await fetch(local(path),{credentials:'same-origin',cache:'no-store',signal:controller.signal});if(!r.ok)throw Error('Chưa thể kiểm tra phiên đăng nhập.');return await r.json();}finally{clearTimeout(timer);}}
async function readAuth(force=false){
 if(authFlight)return authFlight;
 const hint=document.documentElement.dataset.homeSession||'unknown';
 if(!force&&hint==='none'){renderAuth(false);return;}
 if(document.documentElement.dataset.backend==='static'){renderAuth(false);return;}
 const epoch=++authEpoch;
 authFlight=(async()=>{try{
  let state,config,legacy;
  if(hint==='family'||force){state=await identity('api/family/state');}
  else{const result=await identity('api/v1/page-bootstrap?view=identity');state=result.family;config=result.config;legacy=result.snapshot;}
  if(epoch!==authEpoch)return;
  if(state?.authenticated){
   if(!config)config=await identity('api/family/config');if(epoch!==authEpoch)return;
   await loadProfiles();if(epoch!==authEpoch)return;await FamilyProfiles.init({config,state});if(epoch!==authEpoch)return;
   currentFamily=FamilyProfiles.state;renderAuth(true,FamilyProfiles.destination(currentFamily)||local('gia-dinh/'));
  }else if(legacy?.authenticated){currentFamily=null;const target=legacy.staff?(legacy.staff.role==='admin'?'quan-tri/':'giao-vien/'):'tai-khoan/';renderAuth(true,local(target));}
  else renderAuth(false);
 }catch{if(epoch===authEpoch)renderAuth(false);}finally{authFlight=null;}})();return authFlight;
}
for(const event of ['family-state-updated','family-profile-changed'])window.addEventListener(event,()=>{const s=window.FamilyProfiles?.state;if(s?.authenticated){currentFamily=s;renderAuth(true,FamilyProfiles.destination(s)||local('gia-dinh/'));}else renderAuth(false);});
for(const event of ['family-guest','family-access-invalidated'])window.addEventListener(event,()=>{authEpoch++;renderAuth(false);});
const familyChannel=typeof BroadcastChannel==='function'?new BroadcastChannel('5bmath-family-context'):null;
if(familyChannel)familyChannel.onmessage=e=>{if(e.data?.type==='changed')void readAuth(true);};
window.addEventListener('pageshow',e=>{if(e.persisted)void readAuth(true);});
// The presence marker never authenticates an account. Only a successful existing
// identity API changes the CTA; guest documents contain no personalized data.
const params=new URLSearchParams(location.search);
if(params.has('legacy_login'))location.replace(local('legacy-login.html')+location.search+location.hash);
else void readAuth();
const legacyHashes={home:'trang-chu','quy-trinh-hoc':'lo-trinh-nang-luc','chuong-trinh-hoc':'chon-lop','tai-nguyen':'xem-truoc','thi-thu':'xuat-de-clc','tin-tuc':'xem-truoc','tuyen-sinh':'chon-lop','tuyen-dung':'trang-chu'};
const pageHashes={courses:'bai-hoc-toan-lop-5/',exam:'de-thi-thu-toan-vao-lop-6/',practice:'luyen-tap-so-thap-phan/','lesson-decimal':'so-sanh-so-thap-phan/','lesson-percent':'hai-lan-thay-doi-phan-tram/',game:'tro-choi-xep-so-thap-phan/',dashboard:'goc-hoc-tap/'};
function routeHash(){const hash=location.hash.slice(1);if(pageHashes[hash]){location.replace(local(pageHashes[hash]));return;}const target=legacyHashes[hash]||hash;if(target==='video-bai-giang')selectTab('videos');if(target==='xuat-de-clc')selectTab('export');if(legacyHashes[hash]){history.replaceState(null,'','#'+target);document.getElementById(target)?.scrollIntoView();}}
routeHash();window.addEventListener('hashchange',routeHash);
// Existing contact channels remain available without loading the application.
const contact=$('#contact-panel'),chat=$('#chat-toggle'),messenger=$('#messenger-toggle');
function closeContact(){contact.hidden=true;chat.setAttribute('aria-expanded','false');messenger.setAttribute('aria-expanded','false');}
function openContact(button){const opened=!contact.hidden&&button.getAttribute('aria-expanded')==='true';closeContact();if(opened)return;contact.hidden=false;button.setAttribute('aria-expanded','true');$('#web-chat').hidden=button!==chat;$('#messenger-info').hidden=button===chat;$('#contact-title').textContent=button===chat?'Chat với 5BMath':'Liên hệ Messenger';}
chat.onclick=()=>openContact(chat);messenger.onclick=()=>openContact(messenger);$('#contact-close').onclick=closeContact;
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!contact.hidden){closeContact();chat.focus();}});document.addEventListener('click',e=>{if(!e.target.closest('.contact-dock'))closeContact();});
const replies={learning:['Con có thể chọn lớp, luyện đúng chuyên đề cần củng cố và xem bài giảng theo lộ trình.','Khám phá bài tập','#chon-lop'],exam:['Mở Luyện tập để chọn đề sưu tầm, luyện theo chuyên đề hoặc theo trường CLC. Số dư được kiểm tra trước khi xuất đề.','Mở Luyện tập',local('thi-thu/')],enrollment:['Ba mẹ có thể đăng ký kiểm tra đầu vào để tìm hiểu lộ trình và hình thức học phù hợp cho con.','Đăng ký kiểm tra đầu vào',local('dang-ky-kiem-tra-dau-vao/')]};
$$('[data-chat-topic]').forEach(b=>b.onclick=()=>{const r=replies[b.dataset.chatTopic];if(!r)return;$$('[data-chat-topic]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));$('#chat-answer').textContent=r[0];$('#chat-link').textContent=r[1]+' →';$('#chat-link').href=r[2];$('#chat-link').hidden=false;});

})();
