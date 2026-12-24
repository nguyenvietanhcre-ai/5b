/* Per-question feedback and recovery; never fabricates a score on transport errors. */
(function(global){'use strict';
const e=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=v=>Number.isFinite(Number(v))?new Intl.NumberFormat('en',{maximumFractionDigits:2,useGrouping:false}).format(Number(v)):e(v);
let timer=null,version=0,flight=null,resumePoll=null;const urls=new Set();
function renderFeedback(job){
 if(!job)return '';
 const r=job.result,x=job.error,score=job.state==='done'&&typeof r?.score==='number'&&Number.isFinite(r.score)&&r.score>=0&&r.score<=10?r.score:null;
 return `<section class="practice-ai-question practice-ai-inline" data-ai-job="${e(job.id)}" aria-label="Chấm chữa câu hỏi"><h4>${e(job.label||'Nhận xét AI')}</h4>${x?`<div class="practice-ai-error" role="alert"><strong>Lỗi tại: ${e(x.stage)}</strong><p>${e(x.message)}</p></div>`:''}${job.state==='confirm'?`<p>${e(job.transcript?.notice)}</p><label class="field"><span>Nội dung đọc từ bài làm của em</span><textarea data-ai-transcript rows="8" maxlength="20000">${e(job.transcript?.text)}</textarea></label><button type="button" class="btn dark" data-ai-confirm>Xác nhận bản đọc và chấm</button>`:''}${x?.action==='retry'?'<button type="button" class="btn outline" data-ai-retry>Yêu cầu chấm lại</button><p class="muted">Chấm lại tạo một lượt AI mới. Bài làm đã nộp được giữ nguyên.</p>':''}${r?`<p>${score==null?'AI chưa chốt được điểm cho câu này.':`Điểm AI: <strong>${number(score)} / 10</strong>${r.earnedPoints!=null&&r.maxPoints!=null?` · Điểm câu: <strong>${number(r.earnedPoints)} / ${number(r.maxPoints)}</strong>`:''}`}</p>${r.summary?`<p>${e(r.summary)}</p>`:''}${r.criteria?.length?`<ul>${r.criteria.map(c=>`<li><strong>${e(c.title)}:</strong> ${c.earned==null?'Cần kiểm tra':number(c.earned)+'/'+number(c.possible)} — ${e(c.comment)}</li>`).join('')}</ul>`:''}`:''}<p data-ai-message role="status"></p></section>`;
}
function stop(){version++;resumePoll=null;clearTimeout(timer);timer=null;flight=null;for(const url of urls)URL.revokeObjectURL(url);urls.clear();}
async function imagePayload(file){if(!file||!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>10*1024*1024)throw Error('Chọn JPG, PNG hoặc WebP tối đa 10 MB.');const bitmap=await createImageBitmap(file);if(bitmap.width*bitmap.height>16000000){bitmap.close();throw Error('Ảnh quá lớn. Em hãy chụp riêng phần bài làm.');}const ratio=Math.min(1,1800/Math.max(bitmap.width,bitmap.height)),canvas=document.createElement('canvas');canvas.width=Math.round(bitmap.width*ratio);canvas.height=Math.round(bitmap.height*ratio);canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();const data=canvas.toDataURL('image/jpeg',.84).split(',')[1];if(data.length>2800000)throw Error('Ảnh vẫn quá lớn. Em hãy cắt gọn phần bài làm.');return{mime:'image/jpeg',data};}
// Kept for older callers; feedback belongs exclusively to each solution.
function render(){return '';}
function bind(root,exam,reload){stop();if(!root||!exam?.aiAssessment)return;const mine=version,context=PlatformAPI.familyContext,owner=PlatformAPI.snapshot.account?.id,csrf=PlatformAPI.snapshot.csrf;
 const reloadView=async()=>{
  const routeKey=global.location?.href;
  const opened=[...root.querySelectorAll('[data-solution-toggle][aria-expanded="true"]')].map(b=>b.dataset.solutionToggle);
  const drafts=[...root.querySelectorAll('[data-ai-transcript]')].map(t=>({id:t.closest('[data-ai-job]').dataset.aiJob,value:t.value}));
  await reload();
  if(routeKey!==global.location?.href||context!==PlatformAPI.familyContext||owner!==PlatformAPI.snapshot.account?.id||csrf!==PlatformAPI.snapshot.csrf)return;
  const nextRoot=root.id?document.getElementById(root.id):root;if(!nextRoot?.isConnected)return;
  for(const id of opened){const button=[...nextRoot.querySelectorAll('[data-solution-toggle]')].find(b=>b.dataset.solutionToggle===id);if(button?.getAttribute('aria-expanded')==='false')button.click();}
  for(const draft of drafts){const row=[...nextRoot.querySelectorAll('[data-ai-job]')].find(r=>r.dataset.aiJob===draft.id),input=row?.querySelector('[data-ai-transcript]');if(input)input.value=draft.value;}
 };
 const valid=()=>mine===version&&root.isConnected&&context===PlatformAPI.familyContext&&owner===PlatformAPI.snapshot.account?.id&&csrf===PlatformAPI.snapshot.csrf;
 for(const job of exam.aiAssessment.jobs.filter(j=>j.state==='confirm')){const row=root.querySelector('[data-ai-job="'+job.id+'"]');if(!row)continue;const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Xem tệp bài làm AI đã đọc';details.append(summary);row.prepend(details);let loading=false;details.addEventListener('toggle',async()=>{if(!details.open||loading)return;loading=true;try{const response=await fetch('/api/v1/practice-ai/jobs/'+job.id+'/image',{credentials:'same-origin',headers:context?{'X-Family-Context':context}:{},cache:'no-store'});if(!response.ok)throw Error();const blob=await response.blob();if(!valid())return;const url=URL.createObjectURL(blob);urls.add(url);if(blob.type.startsWith('image/')){const image=document.createElement('img');image.src=url;image.alt='Ảnh bài làm đã được đọc của câu '+(job.position+1);image.style.maxWidth='100%';details.append(image);}else{const link=document.createElement('a');link.href=url;link.download='bai-lam.pdf';link.textContent='Tải tệp để đối chiếu';details.append(link);}}catch{if(valid())details.append(document.createTextNode('Chưa tải được tệp. Em hãy kết nối lại trước khi xác nhận.'));}});}
 root.querySelectorAll('[data-ai-confirm],[data-ai-retry]').forEach(button=>button.addEventListener('click',async()=>{if(button.disabled||!valid())return;const row=button.closest('[data-ai-job]'),retry=button.hasAttribute('data-ai-retry');if(retry&&!global.confirm('Yêu cầu một lượt chấm AI mới cho câu này? Bài đã nộp sẽ được giữ nguyên.'))return;button.disabled=true;try{await PlatformAPI.request('practice-ai/jobs/'+row.dataset.aiJob+'/'+(retry?'retry':'confirm'),retry?{confirmed:true}:{text:row.querySelector('[data-ai-transcript]').value},{owner,expectedFamilyContext:context,expectedCsrf:csrf});if(valid())await reloadView();}catch(error){if(valid())row.querySelector('[data-ai-message]').textContent=error.message;}finally{if(button.isConnected)button.disabled=false;}}));
 for(const job of exam.aiAssessment.jobs.filter(j=>j.error?.action==='student')){const row=root.querySelector('[data-ai-job="'+job.id+'"]');if(!row)continue;const label=document.createElement('label');label.className='field';label.textContent='Thay ảnh bài làm để đọc lại (giữ bản đã nộp)';const input=document.createElement('input');input.type='file';input.accept='image/jpeg,image/png,image/webp';label.append(input);const button=document.createElement('button');button.type='button';button.className='btn outline';button.textContent='Đọc ảnh thay thế và chấm lại';button.onclick=async()=>{if(!valid())return;button.disabled=true;try{const image=await imagePayload(input.files[0]);if(!valid())return;await PlatformAPI.request('practice-ai/jobs/'+job.id+'/repair',{image,requestKey:crypto.randomUUID()},{owner,expectedFamilyContext:context,expectedCsrf:csrf});if(valid())await reloadView();}catch(error){if(valid())row.querySelector('[data-ai-message]').textContent=error.message;}finally{if(button.isConnected)button.disabled=false;}};row.append(label,button);}
 const pending=Boolean(exam.aiAssessment.preparePath)||exam.aiAssessment.jobs.some(j=>['queued','running'].includes(j.state));if(!pending)return;
 const assessment=exam.aiAssessment,options={owner,expectedFamilyContext:context,expectedCsrf:csrf};let delay=3500,failures=0;
 resumePoll=()=>{clearTimeout(timer);timer=null;if(valid()&&!document.hidden)timer=setTimeout(poll,100);};
 async function readStatus(){
  try{return await PlatformAPI.request(assessment.statusPath,undefined,options);}
  catch(error){if(error.status===404&&valid()){await reloadView();return null;}throw error;}
 }
 async function poll(){
  if(!valid())return;
  if(document.hidden||flight)return;
  if(document.activeElement?.matches('[data-ai-transcript]')){timer=setTimeout(poll,5000);return;}
  const running={mine};flight=running;let failed=false;
  try{
   if(assessment.preparePath){await PlatformAPI.request(assessment.preparePath,{},options);if(valid())await reloadView();return;}
   if(assessment.statusPath&&assessment.statusVersion){
    let status=await readStatus();if(!valid()||!status)return;
    if(status.version!==assessment.statusVersion){global.BackgroundWork?.invalidate('journey');await reloadView();return;}
    if(status.queuedJobId){
     await PlatformAPI.request('practice-ai/jobs/'+status.queuedJobId+'/process',{},options);if(!valid())return;
     status=await readStatus();if(valid()&&status&&status.version!==assessment.statusVersion){global.BackgroundWork?.invalidate('journey');await reloadView();}
    }
    return;
   }
   // Compatibility with an older backend or a code-only rollback.
   const queued=assessment.jobs.find(j=>j.state==='queued');
   if(queued){await PlatformAPI.request('practice-ai/jobs/'+queued.id+'/process',{},options);if(!valid())return;}
   await reloadView();
  }catch(error){
   failed=true;failures++;if(valid()){const note=root.querySelector('[data-ai-message]');if(note)note.textContent='Chưa tải được kết quả chấm. Đang kết nối lại; bài đã lưu.';}
  }finally{
   if(flight===running)flight=null;if(!failed)failures=0;
   if(valid()&&!document.hidden&&failures<10){delay=Math.min(30000,Math.max(5000,delay*1.5));timer=setTimeout(poll,delay);}
  }
 }
 timer=setTimeout(poll,100);
}
if(typeof window!=='undefined'){document.addEventListener('visibilitychange',()=>{clearTimeout(timer);timer=null;if(!document.hidden)resumePoll?.();});window.addEventListener('online',()=>resumePoll?.());for(const event of['family-access-invalidated','family-profile-changed','family-guest'])window.addEventListener(event,stop);}
global.PracticeAI={render,renderFeedback,bind,stop,formatScore:number};
})(typeof window!=='undefined'?window:globalThis);
