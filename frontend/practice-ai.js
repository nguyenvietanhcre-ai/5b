/* Per-question feedback and recovery; never fabricates a score on transport errors. */
(function(global){'use strict';
const e=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=v=>Number.isFinite(Number(v))?String(Number(Number(v).toFixed(2))):e(v);
let timer=null,version=0,flight=null;const urls=new Set();
function renderFeedback(job){
 const r=job?.result;if(!r)return '';
 const score=job.state==='done'&&typeof r.score==='number'&&Number.isFinite(r.score)&&r.score>=0&&r.score<=10?r.score:null;
 return `<section class="practice-ai-question practice-ai-inline" aria-label="Nhận xét AI"><h4>Nhận xét AI</h4><p>${score==null?'AI chưa chốt được điểm cho câu này.':`Điểm AI: <strong>${number(score)} / 10</strong>${r.earnedPoints!=null&&r.maxPoints!=null?` · Điểm câu: <strong>${number(r.earnedPoints)} / ${number(r.maxPoints)}</strong>`:''}`}</p>${r.summary?`<p>${e(r.summary)}</p>`:''}${r.criteria?.length?`<ul>${r.criteria.map(c=>`<li><strong>${e(c.title)}:</strong> ${c.earned==null?'Cần kiểm tra':e(c.earned)+'/'+e(c.possible)} — ${e(c.comment)}</li>`).join('')}</ul>`:''}</section>`;
}
function stop(){version++;clearTimeout(timer);timer=null;flight=null;for(const url of urls)URL.revokeObjectURL(url);urls.clear();}
async function imagePayload(file){if(!file||!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>10*1024*1024)throw Error('Chọn JPG, PNG hoặc WebP tối đa 10 MB.');const bitmap=await createImageBitmap(file);if(bitmap.width*bitmap.height>16000000){bitmap.close();throw Error('Ảnh quá lớn. Em hãy chụp riêng phần bài làm.');}const ratio=Math.min(1,1800/Math.max(bitmap.width,bitmap.height)),canvas=document.createElement('canvas');canvas.width=Math.round(bitmap.width*ratio);canvas.height=Math.round(bitmap.height*ratio);canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();const data=canvas.toDataURL('image/jpeg',.84).split(',')[1];if(data.length>2800000)throw Error('Ảnh vẫn quá lớn. Em hãy cắt gọn phần bài làm.');return{mime:'image/jpeg',data};}
function render(exam){const a=exam?.aiAssessment;if(!a)return '';
 return `<section class="practice-ai-feedback" data-ai-panel aria-label="Chấm chữa tự luận"><h2 role="status">${e(a.label)}</h2><p data-ai-message role="status"></p><p>${a.finalScore!=null?`Tổng điểm: <strong>${e(a.normalizedScore==null?a.finalScore:Number(a.normalizedScore.toFixed(2)))} / ${e(a.normalizedScore==null?a.maximum:10)}</strong>`:a.weightStatus==='unverified'?'Xem điểm AI từng câu bên dưới. Điểm toàn đề đang chờ bổ sung biểu điểm phù hợp.':'Tổng điểm sẽ được chốt khi các câu tự luận có kết quả hợp lệ.'}</p>${(a.jobs||[]).map(job=>{const r=job.result,x=job.error;return `<article class="practice-ai-question" data-ai-job="${e(job.id)}"><h3>Câu ${Number(job.position)+1} · ${e(job.label)}</h3>${x?`<div class="practice-ai-error" role="alert"><strong>Lỗi tại: ${e(x.stage)}</strong><p>${e(x.message)}</p></div>`:''}${job.state==='confirm'?`<p>${e(job.transcript?.notice)}</p><label class="field"><span>Nội dung đọc từ bài làm của em</span><textarea data-ai-transcript rows="8" maxlength="20000">${e(job.transcript?.text)}</textarea></label><button type="button" class="btn dark" data-ai-confirm>Xác nhận bản đọc và chấm</button>`:''}${x?.action==='retry'?'<button type="button" class="btn outline" data-ai-retry>Yêu cầu chấm lại</button><p class="muted">Chấm lại tạo một lượt AI mới. Bài làm đã nộp được giữ nguyên.</p>':''}${renderFeedback(job)}<p data-ai-message role="status"></p></article>`;}).join('')}</section>`;
}
function bind(root,exam,reload){stop();if(!root||!exam?.aiAssessment)return;const mine=version,context=PlatformAPI.familyContext,owner=PlatformAPI.snapshot.account?.id,csrf=PlatformAPI.snapshot.csrf;
 const valid=()=>mine===version&&root.isConnected&&context===PlatformAPI.familyContext&&owner===PlatformAPI.snapshot.account?.id&&csrf===PlatformAPI.snapshot.csrf;
 for(const job of exam.aiAssessment.jobs.filter(j=>j.state==='confirm')){const row=root.querySelector('[data-ai-job="'+job.id+'"]');if(!row)continue;const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Xem tệp bài làm AI đã đọc';details.append(summary);row.prepend(details);let loading=false;details.addEventListener('toggle',async()=>{if(!details.open||loading)return;loading=true;try{const response=await fetch('/api/v1/practice-ai/jobs/'+job.id+'/image',{credentials:'same-origin',headers:context?{'X-Family-Context':context}:{},cache:'no-store'});if(!response.ok)throw Error();const blob=await response.blob();if(!valid())return;const url=URL.createObjectURL(blob);urls.add(url);if(blob.type.startsWith('image/')){const image=document.createElement('img');image.src=url;image.alt='Ảnh bài làm đã được đọc của câu '+(job.position+1);image.style.maxWidth='100%';details.append(image);}else{const link=document.createElement('a');link.href=url;link.download='bai-lam.pdf';link.textContent='Tải tệp để đối chiếu';details.append(link);}}catch{if(valid())details.append(document.createTextNode('Chưa tải được tệp. Em hãy kết nối lại trước khi xác nhận.'));}});}
 root.querySelectorAll('[data-ai-confirm],[data-ai-retry]').forEach(button=>button.addEventListener('click',async()=>{if(button.disabled||!valid())return;const row=button.closest('[data-ai-job]'),retry=button.hasAttribute('data-ai-retry');if(retry&&!global.confirm('Yêu cầu một lượt chấm AI mới cho câu này? Bài đã nộp sẽ được giữ nguyên.'))return;button.disabled=true;try{await PlatformAPI.request('practice-ai/jobs/'+row.dataset.aiJob+'/'+(retry?'retry':'confirm'),retry?{confirmed:true}:{text:row.querySelector('[data-ai-transcript]').value},{owner,expectedFamilyContext:context,expectedCsrf:csrf});if(valid())await reload();}catch(error){if(valid())row.querySelector('[data-ai-message]').textContent=error.message;}finally{if(button.isConnected)button.disabled=false;}}));
 for(const job of exam.aiAssessment.jobs.filter(j=>j.error?.action==='student')){const row=root.querySelector('[data-ai-job="'+job.id+'"]');if(!row)continue;const label=document.createElement('label');label.className='field';label.textContent='Thay ảnh bài làm để đọc lại (giữ bản đã nộp)';const input=document.createElement('input');input.type='file';input.accept='image/jpeg,image/png,image/webp';label.append(input);const button=document.createElement('button');button.type='button';button.className='btn outline';button.textContent='Đọc ảnh thay thế và chấm lại';button.onclick=async()=>{if(!valid())return;button.disabled=true;try{const image=await imagePayload(input.files[0]);if(!valid())return;await PlatformAPI.request('practice-ai/jobs/'+job.id+'/repair',{image,requestKey:crypto.randomUUID()},{owner,expectedFamilyContext:context,expectedCsrf:csrf});if(valid())await reload();}catch(error){if(valid())row.querySelector('[data-ai-message]').textContent=error.message;}finally{if(button.isConnected)button.disabled=false;}};row.append(label,button);}
 const pending=Boolean(exam.aiAssessment.preparePath)||exam.aiAssessment.jobs.some(j=>['queued','running'].includes(j.state));if(!pending)return;
 const assessment=exam.aiAssessment,options={owner,expectedFamilyContext:context,expectedCsrf:csrf};
 async function readStatus(){
  try{return await PlatformAPI.request(assessment.statusPath,undefined,options);}
  catch(error){if(error.status===404&&valid()){await reload();return null;}throw error;}
 }
 async function poll(){
  if(!valid())return;
  if(document.hidden||flight||document.activeElement?.matches('[data-ai-transcript]')){timer=setTimeout(poll,2500);return;}
  const running={mine};flight=running;
  try{
   if(assessment.preparePath){await PlatformAPI.request(assessment.preparePath,{},options);if(valid())await reload();return;}
   if(assessment.statusPath&&assessment.statusVersion){
    let status=await readStatus();if(!valid()||!status)return;
    if(status.version!==assessment.statusVersion){await reload();return;}
    if(status.queuedJobId){
     await PlatformAPI.request('practice-ai/jobs/'+status.queuedJobId+'/process',{},options);if(!valid())return;
     status=await readStatus();if(valid()&&status&&status.version!==assessment.statusVersion)await reload();
    }
    return;
   }
   // Compatibility with an older backend or a code-only rollback.
   const queued=assessment.jobs.find(j=>j.state==='queued');
   if(queued){await PlatformAPI.request('practice-ai/jobs/'+queued.id+'/process',{},options);if(!valid())return;}
   await reload();
  }catch(error){
   if(valid()){const note=root.querySelector('[data-ai-message]');if(note)note.textContent='Chưa tải được kết quả chấm. Đang kết nối lại; bài đã lưu.';}
  }finally{
   if(flight===running)flight=null;
   if(valid())timer=setTimeout(poll,3500);
  }
 }
 timer=setTimeout(poll,100);
}
if(typeof window!=='undefined'){window.addEventListener('online',()=>{if(timer)document.dispatchEvent(new CustomEvent('practice-ai-online'));});for(const event of['family-access-invalidated','family-profile-changed','family-guest'])window.addEventListener(event,stop);}
global.PracticeAI={render,renderFeedback,bind,stop};
})(typeof window!=='undefined'?window:globalThis);
