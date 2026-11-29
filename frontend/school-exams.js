'use strict';
(()=>{
 const $=id=>document.getElementById(id),api=PlatformAPI,E=SolutionView.escape;
 const el=(tag,text='')=>{const n=document.createElement(tag);n.textContent=text;return n;};
 let schools=[],exam=null,index=0,epoch=0,busy=false,chain=Promise.resolve(),timer=null,context='',ready=false,lastAuto=0,startRequest=null,uploadJob=null;
 const drafts=new Map(),urls=new Set(),say=t=>$('status').textContent=t;
 async function call(path,body){
  if(!ready||context!==api.familyContext)throw new Error('Hồ sơ đã thay đổi. Hãy tải lại.');
  const e=epoch,r=await api.request('school-exams'+path,body,{expectedFamilyContext:context});
  if(e!==epoch)throw new Error('Hồ sơ đã thay đổi.');return r;
 }
 function controls(){
  for(const b of document.querySelectorAll('button'))if(!b.closest('.practice-scratch'))b.disabled=busy;
  for(const input of document.querySelectorAll('.practice-answer-controls input,.practice-answer-controls textarea'))input.disabled=busy||Boolean(exam?.submitted);
  if($('previous'))$('previous').disabled=busy||index===0;
  if($('next'))$('next').disabled=busy||index>=((exam?.questions.length||1)-1);
  $('save').hidden=Boolean(exam?.submitted);$('submit').hidden=Boolean(exam?.submitted);
  for(const id of ['pdf','pdf-solutions'])$(id).disabled=busy||exam?.exportableSource===false;
  if(!exam){const school=schools.find(s=>s.id===$('school').value);$('official').disabled=busy||school?.availability?.[$('year').value]?.exportableSource===false;}
 }
 function act(fn,lock=true){
  const e=epoch,task=chain.then(async()=>{if(e!==epoch)return;if(lock){busy=true;controls();}
   try{await fn();}catch(error){say(error.message);throw error;}finally{if(lock){busy=false;controls();}}
  });chain=task.catch(()=>{});return task;
 }
 const action=fn=>()=>{act(fn).catch(()=>{});};
 function fieldValues(q,answer){
  const fields=q.answerFields||[];let values={};try{values=JSON.parse(answer||'{}');if(!values||typeof values!=='object'||Array.isArray(values))values={};}catch{}
  if(fields.length===1&&fields[0].kind==='short'&&!String(answer||'').trim().startsWith('{'))values[fields[0].id]=answer||'';
  return Object.fromEntries(fields.map(f=>[f.id,typeof values[f.id]==='string'?values[f.id]:'']));
 }
 const done=i=>{const q=exam.questions[i];if(q.attachments?.length)return true;if(!q.answerFields)return Boolean(String(exam.answers[i]||'').trim());const values=fieldValues(q,exam.answers[i]);return q.answerFields.every(f=>values[f.id].trim());};
 function rememberField(q,id,value){const values=fieldValues(q,exam.answers[index]);values[id]=value;remember(q.answerFields.length===1&&q.answerFields[0].kind==='short'?value:JSON.stringify(values));}
 function appendUploads(q,answer){
  const uploads=el('section');uploads.className='school-uploads';uploads.append(el('h3','Ảnh / PDF bài làm'));
  if(!exam.submitted){uploads.append(el('p','Em có thể gõ bài, tải ảnh/PDF, hoặc dùng cả hai. Tối đa 3 tệp mỗi câu; JPG, PNG, WebP hoặc PDF, mỗi tệp tối đa 2 MB. PDF tối đa 8 trang.'));const tools=el('div');tools.className='school-upload-actions';const file=document.createElement('input');file.type='file';file.id='essay-file';file.accept='image/jpeg,image/png,image/webp,application/pdf';file.setAttribute('aria-label','Chọn ảnh hoặc PDF bài làm');file.onchange=()=>{uploadJob=file.files[0]?{file:file.files[0],position:index,key:crypto.randomUUID()}:null;};const button=el('button','Tải bài làm lên');button.type='button';button.id='upload-image';button.className='btn dark';button.onclick=action(upload);tools.append(file,button);uploads.append(tools);}
  const list=el('div');list.className='school-images';uploads.append(list);answer.append(uploads);if(!q.attachments?.length)list.append(el('p','Chưa có tệp bài làm.'));else void images(q,list);
 }
 function progress(){
  if(!exam)return;$('learning-answered').textContent=`${exam.questions.filter((q,i)=>done(i)).length} / ${exam.questions.length} câu/ý đã trả lời`;
  $('question-grid').replaceChildren();exam.questions.forEach((q,i)=>{const b=el('button',String(i+1));b.type='button';b.dataset.question=i;b.className=(i===index?'current ':'')+(done(i)?'done':'');b.setAttribute('aria-current',i===index?'step':'false');b.setAttribute('aria-label',q.label+(done(i)?' · Đã trả lời':' · Chưa trả lời'));b.onclick=action(()=>navigate(i));$('question-grid').append(b);});
 }
 function remember(value){if(!exam||exam.submitted)return;exam.answers[index]=value;drafts.set(index,value);progress();$('answer-save-status').textContent='Đang lưu…';clearTimeout(timer);timer=setTimeout(()=>act(flush,false).catch(()=>{}),450);}
 async function flush(){
  clearTimeout(timer);
  while(drafts.size&&exam&&!exam.submitted){
   const [position,value]=drafts.entries().next().value,r=await call('/attempts/'+exam.attemptId+'/answers',{position,answer:value,revision:exam.revision});exam.revision=r.exam.revision;
   if(r.exam.submitted){exam=r.exam;drafts.clear();render();say('Đã hết giờ. Hệ thống chốt bản đã lưu.');return;}
   if(drafts.get(position)===value){drafts.delete(position);exam.answers[position]=r.exam.answers[position];}
  }
  if(exam)$('answer-save-status').textContent='Đã lưu';
 }
 async function binary(path){
  const e=epoch,bound=context;if(!ready||bound!==api.familyContext)throw new Error('Hồ sơ đã thay đổi.');
  const r=await fetch('/api/v1/school-exams'+path,{credentials:'same-origin',cache:'no-store',headers:{'X-Family-Context':bound}});
  if(!r.ok){const d=await r.json();throw new Error(d.error||'Không tải được tệp.');}
  const blob=await r.blob();if(e!==epoch||bound!==api.familyContext)throw new Error('Hồ sơ đã thay đổi.');
  const url=URL.createObjectURL(blob);urls.add(url);return url;
 }
 async function images(q,container){
  const current=exam.attemptId,position=index,e=epoch;
  for(const a of q.attachments||[]){
   const box=el('div');box.className='school-image';box.append(el('p',a.filename));const isPdf=a.mime==='application/pdf';const img=isPdf?null:document.createElement('img');if(img){img.alt='Ảnh bài làm viết tay — '+q.label;box.append(img);}else box.append(el('p','PDF bài làm'));
   const actions=el('div');actions.className='actions';const link=el('a',isPdf?'Xem / tải PDF':'Xem ảnh lớn');link.target='_blank';link.rel='noopener';actions.append(link);
   if(!exam.submitted){const remove=el('button',isPdf?'Xóa PDF':'Xóa ảnh');remove.type='button';remove.className='btn outline';remove.onclick=action(async()=>{await flush();if(exam.submitted)return;const r=await call('/attempts/'+exam.attemptId+'/attachments/'+a.id+'/remove',{revision:exam.revision});exam=r.exam;render();say('Đã xóa ảnh khỏi câu này.');});actions.append(remove);}
   box.append(actions);container.append(box);
   try{const url=await binary('/attempts/'+current+'/attachments/'+a.id);if(e!==epoch||exam?.attemptId!==current||index!==position){URL.revokeObjectURL(url);urls.delete(url);return;}if(img)img.src=url;link.href=url;}catch(error){if(e===epoch)box.append(el('p',error.message));}
  }
 }
 function render(){
  PracticeScratchpad.unmount();if(!exam)return;for(const url of urls)URL.revokeObjectURL(url);urls.clear();index=Math.min(index,exam.questions.length-1);const q=exam.questions[index];
  say(exam.submitted?'Bài đã được nộp và khóa.':'Bài làm được tự động lưu theo từng câu.');
  $('chooser').hidden=true;$('school-runner').hidden=false;$('title').textContent=exam.title;$('review').textContent=exam.review+(exam.exportableSource===false?' Bài cũ chưa đủ nguồn: '+exam.sourceCompletenessNote+' Chọn đề khác rồi mở lại Trường → Năm để lấy bản đầy đủ; lịch sử và bài làm này vẫn giữ nguyên.':'');
  if(!exam.presentation&&exam.exportableSource!==false)$('review').textContent+=' Bài này giữ thứ tự đã lưu trước đây. Chọn lại Trường → Năm để mở bản luyện sắp xếp mới.';
  $('result').textContent=exam.submitted?`Đã nộp bài · Đúng ${exam.correct}/${exam.graded} câu/ý có chấm đáp số. ${exam.ungraded?exam.ungraded+' câu/ý đã lưu để đối chiếu; chưa được chấm tự động.':''}`:'';
  const pane=$('question-pane');
  pane.innerHTML='<div class="practice-sticky-stack"><div class="practice-question-meta"><span class="tag sage">'+E(q.label)+' · '+(index+1)+' / '+exam.questions.length+'</span><span class="practice-time-badge" id="learning-timer" role="timer" aria-live="off"></span></div><div class="practice-question-text" tabindex="0" aria-label="Đề bài">'+QuestionFrame.prompt({...q,text:q.problem},{provider:'main',multiline:true,tag:'h2'})+'</div><div class="practice-answer-controls" id="answer-controls"></div><div class="practice-question-navigation"><button type="button" id="previous" class="btn outline">← Câu trước</button><button type="button" id="next" class="btn dark">Câu sau →</button></div></div>'+(exam.submitted?'':PracticeScratchpad.markup());
  const prompt=pane.querySelector('.practice-question-text');
  if(q.sourceImages?.length){const summary=el('details');summary.open=true;summary.append(el('summary','Đề bài bằng chữ'),el('p',q.problem));prompt.replaceChildren(el('h2',q.label+' — Câu hỏi phiên bản này'),summary,el('h3','Ảnh đối chiếu công thức và hình vẽ'));void sourceImages(q,prompt);}
  if(q.questionClarification){const clarification=el('p',q.questionClarification.replace(/^\d{4}-\d{2}-\d{2}:\s*/,'').replace(/^Người dùng xác nhận đề quy định/,'Đề quy định'));clarification.className='learning-notice';prompt.prepend(clarification);}
  if(q.sourceStatus!=='solved'){const note=el('p',q.missingSource?'Tài liệu sưu tầm thiếu nội dung câu này. Không tính điểm tự động; lời giải chỉ ghi tình trạng nguồn.':(q.sourceNote||'Câu này cần đối chiếu dữ kiện của tài liệu gốc. Bài làm được lưu, không chấm tự động.'));note.className='learning-notice';prompt.prepend(note);}
  const answer=$('answer-controls');
  if(q.answerFields){
   const meta=pane.querySelector('.practice-question-meta'),source=el('span','Gốc: '+q.originalLabel);source.className='school-original-label';meta.append(source);
   const section=el('p',(q.section==='written'?'Phần 2 · Trình bày lập luận':'Phần 1 · Nhập đáp án')+' · '+q.difficultyLabel);section.className='school-section-label';prompt.prepend(section);
   if(q.answerInstruction){const hint=el('p',q.answerInstruction);hint.className='learning-notice';answer.append(hint);}
   const values=fieldValues(q,exam.answers[index]),group=el('div');group.className='school-answer-fields';
   q.answerFields.forEach((f,n)=>{
    const box=el('div');box.className='school-answer-field'+(f.kind==='explanation'?' school-explanation-field':'');const id=n===0?'school-answer':'school-answer-'+f.id;
    const label=el('label',f.label+(f.unit?' ('+f.unit+')':''));label.htmlFor=id;box.append(label);
    if(exam.submitted&&f.kind==='explanation'){const text=el('div',values[f.id]||'Em chưa nhập phần trình bày bằng chữ.');text.className='school-answer-readonly';text.dataset.answerField=f.id;box.append(text);}
    else{const input=document.createElement(f.kind==='explanation'?'textarea':'input');input.id=id;input.dataset.answerField=f.id;input.value=values[f.id];input.className=f.kind==='explanation'?'school-essay-text':'school-short-answer';input.maxLength=f.kind==='explanation'?20000:2000;input.autocomplete='off';if(f.kind==='explanation'){input.rows=14;input.placeholder='Em trình bày cách suy luận, giải thích hoặc chứng minh tại đây…';input.setAttribute('aria-required','true');}input.oninput=()=>rememberField(q,f.id,input.value);box.append(input);}
    const check=exam.submitted?q.answerChecks?.find(c=>c.id===f.id):null;if(check){const note=el('p',check.correct===null?'Đã lưu để đối chiếu / chấm':check.correct?'Đáp án đúng':'Đáp án chưa đúng');note.className='school-field-check';box.append(note);}group.append(box);
   });answer.append(group);if(q.requiresExplanation)appendUploads(q,answer);
  }else if(q.responseMode==='choice'){
   const group=el('fieldset');group.className='answers';group.style.border='0';group.append(el('legend','Chọn một phương án'));
   for(const o of QuestionFrame.choices(q,{provider:'main'})){const label=el('label');label.className='answer';const input=document.createElement('input');input.type='radio';input.name='learning-answer';input.value=o.submitValue;input.checked=exam.answers[index]===o.submitValue;input.onchange=()=>remember(input.value);label.append(input,el('b',o.label),document.createTextNode(q.sourceImages?.length&&/^[ABCD]$/.test(o.text)?'Phương án trong đề gốc':o.text));group.append(label);}answer.append(group);
  }else if(q.responseMode==='essay'){
   const label=el('label','Trình bày bài làm của em');label.htmlFor='school-answer';answer.append(label);
   if(exam.submitted){const text=el('div',exam.answers[index]||'Em chưa nhập bài làm bằng chữ.');text.className='school-answer-readonly';answer.append(text);}
   else{const input=document.createElement('textarea');input.id='school-answer';input.className='school-essay-text';input.rows=14;input.maxLength=20000;input.placeholder='Em trình bày từng bước giải tại đây…';input.value=exam.answers[index]||'';input.oninput=()=>remember(input.value);answer.append(input);}
   appendUploads(q,answer);
  }else{
   const label=el('label',q.unit?'Đáp số ('+q.unit+')':'Đáp số');label.htmlFor='school-answer';const input=document.createElement('input');input.id='school-answer';input.className='school-short-answer';input.value=exam.answers[index]||'';input.maxLength=2000;input.autocomplete='off';input.oninput=()=>remember(input.value);answer.append(label,input);
  }
  if(exam.submitted){
   const detail=el('section');detail.className='school-solution';detail.append(el('h3',q.correct===null?'Chờ đối chiếu/chấm':q.correct?'Đáp số đúng':'Đáp số chưa đúng'));
   const toggle=el('button','Xem lời giải');toggle.type='button';toggle.className='btn outline';toggle.setAttribute('aria-expanded','false');const solution=el('div');solution.hidden=true;
   const thinking=el('section'),key=el('section'),steps=el('section');thinking.className='school-thinking';key.className='school-key';steps.className='school-detail';
   thinking.append(el('h4','Định hướng tư duy'),el('p','Em thử nghĩ: '+q.method+' giúp liên hệ những dữ kiện nào trong đề?'));key.append(el('h4','Điểm mấu chốt'),el('p',q.method));steps.append(el('h4','Bài giải chi tiết'));
   for(const s of q.steps)steps.append(el('p',s));steps.append(el('p','Đáp số: '+q.answer));for(const [i,r] of (q.rationales||[]).entries())steps.append(el('p',String.fromCharCode(65+i)+': '+r));solution.append(thinking,key,steps);
   toggle.onclick=()=>{solution.hidden=!solution.hidden;toggle.setAttribute('aria-expanded',String(!solution.hidden));toggle.textContent=solution.hidden?'Xem lời giải':'Ẩn lời giải';};detail.append(toggle,solution);answer.append(detail);
  }
  $('previous').onclick=action(()=>navigate(index-1));$('next').onclick=action(()=>navigate(index+1));progress();controls();
  if(!exam.submitted)PracticeScratchpad.mount('school:'+exam.attemptId+':'+(index+1));tick();history.replaceState(null,'','#'+exam.attemptId);
 }
 async function navigate(position){if(!exam||position<0||position>=exam.questions.length)return;await flush();await call('/attempts/'+exam.attemptId+'/cursor',{position});index=position;uploadJob=null;render();$('question-pane').scrollIntoView({block:'start'});$('question-pane .practice-question-text').focus({preventScroll:true});}
 async function upload(){
  const job=uploadJob,e=epoch;if(!job||job.position!==index){say('Hãy chọn ảnh cho câu tự luận hiện tại.');return;}if(job.file.size>2*1024*1024){say('Tệp tối đa 2 MB.');return;}
  await flush();if(exam.submitted)return;
  const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(job.file);});if(e!==epoch)throw new Error('Hồ sơ đã thay đổi.');
  const r=await call('/attempts/'+exam.attemptId+'/attachments',{position:job.position,filename:job.file.name,mime:job.file.type,data,revision:exam.revision,requestKey:job.key});exam=r.exam;uploadJob=null;render();say('Đã lưu tệp bài làm vào câu này.');
 }
 function years(preferred){
  const s=schools.find(s=>s.id===$('school').value);$('year').replaceChildren();for(const y of s?.years||[]){const o=el('option',String(y));o.value=y;$('year').append(o);}if((s?.years||[]).some(y=>String(y)===preferred))$('year').value=preferred;yearNote();
 }
 function yearNote(){const school=$('school').value,y=$('year').value,s=schools.find(s=>s.id===school),info=s?.availability?.[y],notes=s?.notices?.[y]||[];$('year-note').textContent=info?.exportableSource===false?'Chưa có đủ nguồn để xuất đề đầy đủ. '+info.sourceCompletenessNote:notes.length?[...new Set(notes)].join(' '):'Giữ đủ các câu nguồn; lời giải có ghi chú riêng khi dữ kiện cần đối chiếu.';$('official').disabled=busy||info?.exportableSource===false;}
 $('school').onchange=()=>years();$('year').onchange=yearNote;
 async function sourceImages(q,target){
  const current=exam.attemptId,position=index,e=epoch;
  for(const name of q.sourceImages||[]){const box=el('div');box.className='school-source';const img=el('img');img.alt='Câu hỏi gốc — '+(q.originalLabel||q.label);const link=el('a','Mở ảnh câu hỏi lớn');link.target='_blank';link.rel='noopener';box.append(img,link);target.append(box);try{const url=await binary('/attempts/'+current+'/media/'+name);if(e!==epoch||exam?.attemptId!==current||index!==position){URL.revokeObjectURL(url);urls.delete(url);return;}img.src=url;link.href=url;}catch(error){box.append(el('p',error.message));}}
 }
 async function meta(){
  const credits=await api.request('member-entitlements',undefined,{expectedFamilyContext:context}); const balance=credits.balances.exam_school; $('school-credits').replaceChildren(el('h2','Lượt đề theo trường còn '+balance.remaining),el('p','Kỳ này: '+balance.monthly+' · Mua riêng: '+balance.purchased+'. Tạo bài thành công mới trừ 1 lượt; mở lại bài và tải lại PDF không trừ thêm. Đề và câu có số dư riêng.'));
  const r=await call(''),selected=$('school').value||new URLSearchParams(location.search).get('school'),year=$('year').value;schools=r.schools;$('selector').hidden=false;$('school').replaceChildren();for(const s of schools){const o=el('option',s.name);o.value=s.id;$('school').append(o);}if(schools.some(s=>s.id===selected))$('school').value=selected;years(year);
  $('history').replaceChildren();for(const h of r.history){const b=el('button',h.title+(h.submitted?' · Đã nộp':' · Đang làm'));b.className='btn outline';b.onclick=action(async()=>{await flush();const r=await call('/attempts/'+h.id);exam=r.exam;index=exam.index||0;render();});$('history').append(b);}
  $('profile').replaceChildren(el('p',r.profile.review),el('p',r.profile.blueprint.reference));for(const s of r.profile.statistics)$('profile').append(el('p',`${s.topic}: ${s.papers}/${s.totalPapers} đề độc lập, ${s.items} lượt câu/ý.`));
 }
 async function submit(){await flush();if(!exam||exam.submitted)return;const r=await call('/attempts/'+exam.attemptId+'/submit',{answers:exam.answers,revision:exam.revision});exam=r.exam;drafts.clear();render();await meta();say('Đã nộp bài.');}
 function tick(){if(!exam)return;const timer=$('learning-timer');if(!timer)return;if(exam.submitted){timer.textContent='Đã nộp';return;}const remaining=Math.max(0,Math.floor((new Date(exam.dueAt)-Date.now())/1000));timer.textContent='◷ '+Math.floor(remaining/60)+':'+String(remaining%60).padStart(2,'0');if(remaining===0&&!busy&&Date.now()-lastAuto>10000){lastAuto=Date.now();act(submit).catch(()=>{});}}
 for(const kind of ['official','simulation'])$(kind).onclick=action(async()=>{await flush();const signature=kind+':'+$('school').value+':'+$('year').value;if(!startRequest||startRequest.signature!==signature)startRequest={signature,key:crypto.randomUUID()};const r=await call('/start',{school:kind==='simulation'?'cau-giay':$('school').value,kind,year:kind==='official'?Number($('year').value):null,requestKey:startRequest.key});startRequest=null;exam=r.exam;index=exam.index||0;drafts.clear();render();say('Làm từng câu. Bài gõ được tự động lưu.');});
 $('save').onclick=action(flush);
 $('submit').onclick=action(async()=>{await flush();if(exam.submitted)return;const missing=exam.questions.filter((q,i)=>!done(i)).length;$('submit-notice').textContent=missing?`Em còn ${missing} câu/ý chưa có bài làm. Ảnh và bài gõ sẽ được khóa khi nộp.`:'Bài gõ và ảnh đã lưu sẽ được khóa khi nộp.';$('submit-dialog').showModal();});
 $('continue').onclick=()=> $('submit-dialog').close();$('confirm-submit').onclick=()=>{$('submit-dialog').close();act(submit).catch(()=>{});};
 $('back').onclick=action(async()=>{await flush();PracticeScratchpad.unmount();exam=null;drafts.clear();$('school-runner').hidden=true;$('chooser').hidden=false;history.replaceState(null,'',location.pathname);await meta();});
 for(const action of ['pdf','pdf-solutions'])$(action).onclick=()=>{act(async()=>{await flush();const url=await binary('/attempts/'+exam.attemptId+'/'+action),a=el('a');a.href=url;a.download='5BMath-'+exam.id+(action==='pdf-solutions'?'-loi-giai':'')+'.pdf';a.click();}).catch(()=>{});};
 function clear(){epoch++;ready=false;clearTimeout(timer);PracticeScratchpad.unmount();drafts.clear();exam=null;uploadJob=null;for(const u of urls)URL.revokeObjectURL(u);urls.clear();$('school-runner').hidden=true;$('selector').hidden=true;$('history').replaceChildren();$('question-pane').replaceChildren();$('submit-dialog').close();say('Hồ sơ đã thay đổi. Hãy tải lại trang.');}
 for(const e of ['family-access-invalidated','family-profile-changed','family-guest'])window.addEventListener(e,clear);
 window.addEventListener('hashchange',()=>{
  const id=location.hash.slice(1);if(!ready||!id||id===exam?.attemptId||!/^[a-f0-9]{32}$/.test(id))return;
  act(async()=>{await flush();const r=await call('/attempts/'+id);PracticeScratchpad.unmount();exam=r.exam;index=exam.index||0;drafts.clear();uploadJob=null;render();}).catch(()=>{if(exam)history.replaceState(null,'','#'+exam.attemptId);});
 });
 window.addEventListener('beforeunload',e=>{if(drafts.size||busy){e.preventDefault();e.returnValue='';}});setInterval(tick,1000);
 act(async()=>{await api.refresh({compact:true});context=api.familyContext;ready=true;await meta();say('Chọn Trường → Năm để làm đề đã có trong kho.');const id=location.hash.slice(1);if(/^[a-f0-9]{32}$/.test(id)){const r=await call('/attempts/'+id);exam=r.exam;index=exam.index||0;render();}}).catch(()=>{});
})();
