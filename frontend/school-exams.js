'use strict';
(()=>{
 const $=id=>document.getElementById(id),api=PlatformAPI,E=SolutionView.escape;
 const displayPoints=v=>Number.isFinite(Number(v))?new Intl.NumberFormat('en',{maximumFractionDigits:2,useGrouping:false}).format(Number(v)):'…';
 const el=(tag,text='')=>{const n=document.createElement(tag);n.textContent=text;return n;};
 let schools=[],exam=null,index=0,epoch=0,busy=false,chain=Promise.resolve(),timer=null,context='',ready=false,lastAuto=0,startRequest=null,uploadJob=null;
 let saving=null,cursorPending=null;
 const drafts=new Map(),confirmed=new Map(),urls=new Set(),say=t=>$('status').textContent=t;
 async function call(path,body,options={}){
  if(!ready||context!==api.familyContext)throw new Error('Hồ sơ đã thay đổi. Hãy tải lại.');
  const e=epoch,r=await api.request('school-exams'+path,body,{...options,expectedFamilyContext:context});
  if(e!==epoch)throw new Error('Hồ sơ đã thay đổi.');return r;
 }
 function controls(){
  for(const b of document.querySelectorAll('button'))if(!b.closest('.practice-scratch,.question-review-actions,.question-action-dialog'))b.disabled=busy;
  for(const input of document.querySelectorAll('.practice-answer-controls input,.practice-answer-controls textarea,.practice-answer-controls select'))if(!input.closest('.practice-ai-inline'))input.disabled=busy||Boolean(exam?.submitted);
  if($('previous'))$('previous').disabled=busy||index===0;
  if($('next'))$('next').disabled=busy||index>=((exam?.questions.length||1)-1);
  $('save').hidden=Boolean(exam?.submitted);$('submit').hidden=Boolean(exam?.submitted);
  for(const id of ['pdf','pdf-solutions'])$(id).disabled=busy;
  if(!exam){const school=schools.find(s=>s.id===$('school').value);$('official').disabled=busy;}
 }
 function act(fn,lock=true){
  const e=epoch,task=chain.then(async()=>{if(e!==epoch)return;if(lock){busy=true;controls();}
   try{await fn();}catch(error){say(error.message);throw error;}finally{if(lock){busy=false;controls();}}
  });chain=task.catch(()=>{});return task;
 }
 const action=fn=>()=>{act(fn).catch(()=>{});};
 function fieldValues(q,answer){
  const fields=q.answerFields||[];let values={};try{values=JSON.parse(answer||'{}');if(!values||typeof values!=='object'||Array.isArray(values))values={};}catch{}
  const short=fields.filter(f=>f.kind!=='explanation');
  if(short.length===1&&!String(answer||'').trim().startsWith('{'))values[short[0].id]=answer||'';
  return Object.fromEntries(fields.map(f=>[f.id,typeof values[f.id]==='string'?values[f.id]:'']));
 }
 const done=i=>{const q=exam.questions[i];if(q.attachments?.length)return true;if(!q.answerFields)return Boolean(String(exam.answers[i]||'').trim());const values=fieldValues(q,exam.answers[i]);return q.answerFields.filter(f=>!q.writingOnly||f.kind==='explanation').every(f=>values[f.id].trim());};
 function rememberField(q,id,value){remember(QuestionFrame.serializeField(q,exam.answers[index],id,value));}
 function appendUploads(q,answer){
  const uploads=el('section');uploads.className='school-uploads';uploads.append(el('h3','Ảnh / PDF bài làm'));
  if(!exam.submitted){uploads.append(el('p','Em có thể gõ bài, tải ảnh/PDF, hoặc dùng cả hai. Tối đa 3 tệp mỗi câu; JPG, PNG, WebP hoặc PDF, mỗi tệp tối đa 2 MB. PDF tối đa 8 trang.'));const tools=el('div');tools.className='school-upload-actions';const file=document.createElement('input');file.type='file';file.id='essay-file';file.accept='image/jpeg,image/png,image/webp,application/pdf';file.setAttribute('aria-label','Chọn ảnh hoặc PDF bài làm');file.onchange=()=>{uploadJob=file.files[0]?{file:file.files[0],position:index,key:crypto.randomUUID()}:null;};const button=el('button','Tải bài làm lên');button.type='button';button.id='upload-image';button.className='btn dark';button.onclick=action(upload);tools.append(file,button);uploads.append(tools);}
  const list=el('div');list.className='school-images';uploads.append(list);answer.append(uploads);if(!q.attachments?.length)list.append(el('p','Chưa có tệp bài làm.'));else void images(q,list);
 }
 function progress(){
  if(!exam)return;$('learning-answered').textContent=`${exam.questions.filter((q,i)=>done(i)).length} / ${exam.questions.length} câu/ý đã trả lời`;
  if($('question-grid').children.length===exam.questions.length){for(const b of $('question-grid').children){const i=Number(b.dataset.question);b.classList.toggle('current',i===index);b.classList.toggle('done',done(i));b.setAttribute('aria-current',i===index?'step':'false');b.setAttribute('aria-label',exam.questions[i].label+(done(i)?' · Đã trả lời':' · Chưa trả lời'));}return;}
  $('question-grid').replaceChildren();exam.questions.forEach((q,i)=>{const b=el('button',String(i+1));b.type='button';b.dataset.question=i;b.className=(i===index?'current ':'')+(done(i)?'done':'');b.setAttribute('aria-current',i===index?'step':'false');b.setAttribute('aria-label',q.label+(done(i)?' · Đã trả lời':' · Chưa trả lời'));b.onclick=()=>navigate(i);$('question-grid').append(b);});
 }
 let idleSave=null;function scheduleSave(){clearTimeout(idleSave);if(drafts.size)idleSave=setTimeout(()=>{if(!document.hidden)flush({},false).catch(()=>{});},10000);}
 function remember(value){if(!exam||exam.submitted)return;const key=exam.attemptId+':'+index;if(!confirmed.has(key))confirmed.set(key,exam.answers[index]);exam.answers[index]=value;if(!saving&&value===confirmed.get(key))drafts.delete(index);else drafts.set(index,value);scheduleSave();window.PracticeSession?.backup();progress();$('answer-save-status').textContent='Đã giữ trên thiết bị · Lưu khi rời câu';}
 async function flush(options={},includeScratch=true){
  clearTimeout(idleSave);idleSave=null;
  const pending=new Map(drafts),cursor=cursorPending,previous=saving;
  const task=(async()=>{if(previous)await previous;await drain(pending,cursor,options);})();saving=task;
  try{await task;if(!options.keepalive&&includeScratch)await window.PracticeScratchpad?.flush?.(options);}finally{if(saving===task)saving=null;}
 }
 async function drain(pending,cursor,options){
  for(const [position,value]of pending){
   if(!exam||exam.submitted)return;if(!drafts.has(position))continue;
   const r=await call('/attempts/'+exam.attemptId+'/answers',{position,answer:value,revision:exam.revision},options);exam.revision=r.exam.revision;confirmed.set(exam.attemptId+':'+position,value);window.PracticeSession?.backup();
   if(r.exam.submitted){exam=r.exam;drafts.clear();render();say('Đã hết giờ. Hệ thống chốt bản đã lưu.');return;}
   if(drafts.get(position)===value){drafts.delete(position);exam.answers[position]=r.exam.answers[position];}
  }
  if(cursor&&exam&&!exam.submitted&&cursorPending){await call('/attempts/'+exam.attemptId+'/cursor',{position:cursor.position},options);if(cursorPending===cursor)cursorPending=null;}
  if(exam)$('answer-save-status').textContent=drafts.size?'Đã giữ trên thiết bị · Lưu khi rời câu':'Đã lưu';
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
 function nativePrompt(q){
  const host=document.createElement('div');host.className='school-native-prompt';
  if(q.nativePrompt.length&&!q.nativePrompt.some(Array.isArray)&&StudySolution.nativeBlocks){host.innerHTML=QuestionFrame.prompt({...q,text:q.problem},{provider:'main',tag:'p'});return host;}
  const allowed=new Set(['table','thead','tbody','tr','th','td','p','strong','span']);
  function content(block){if(block.type==='math'){const span=document.createElement('span');span.innerHTML=StudySolution.math(block);return span;}if(block.type==='element'&&allowed.has(block.tag)){const node=document.createElement(block.tag);for(const child of block.children||[])node.append(content(child));return node;}return document.createTextNode(block.text||'');}
  for(const line of q.nativePrompt){const p=document.createElement('div');p.className='school-native-line';for(const block of Array.isArray(line)?line:[line])p.append(content(block));host.append(p);}
  for(const diagram of q.nativeDiagrams||[]){if(!/^data:image\/(?:png|jpeg|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$/.test((diagram.dataUrl||diagram.src)))continue;const figure=document.createElement('figure'),image=document.createElement('img');image.src=diagram.dataUrl||diagram.src;image.alt=diagram.alt||'Hình minh họa câu hỏi';if(Number(diagram.width)>0)image.width=diagram.width;if(Number(diagram.height)>0)image.height=diagram.height;image.style.maxWidth='100%';image.style.height='auto';figure.append(image);host.append(figure);}
  return host;
 }
 function render(questionOnly=false){
  PracticeScratchpad.unmount();if(!exam)return;for(const url of urls)URL.revokeObjectURL(url);urls.clear();index=Math.min(index,exam.questions.length-1);const q=exam.questions[index];
  say(exam.submitted?'Bài đã được nộp và khóa.':'Bài làm được lưu khi em chuyển câu, lưu nháp hoặc nộp bài.');
  $('chooser').hidden=true;$('school-runner').hidden=false;$('title').textContent=exam.title;$('review').textContent=exam.review+(exam.exportableSource===false?' Bài cũ chưa đủ nguồn: '+exam.sourceCompletenessNote+' Chọn đề khác rồi mở lại Trường → Năm để lấy bản đầy đủ; lịch sử và bài làm này vẫn giữ nguyên.':'');
  if(!exam.presentation&&exam.exportableSource!==false)$('review').textContent+=' Bài này giữ thứ tự đã lưu trước đây. Chọn lại Trường → Năm để mở bản luyện sắp xếp mới.';
  $('result').textContent=exam.submitted?(exam.aiAssessment?(exam.reviewScore!=null?`Điểm bài làm: ${displayPoints(exam.reviewScore)}/10 · Đã chấm xong.`:exam.aiAssessment.label+'. Bài làm đã được lưu.'):`Đã nộp bài · Đúng ${exam.correct}/${exam.graded} câu/ý có chấm đáp số.`):'';
  document.getElementById('school-retake-action')?.remove();
  if(exam.submitted){const actions=el('div');actions.id='school-retake-action';actions.className='actions';const retry=el('button','Làm lại đề này');retry.type='button';retry.className='btn dark';let requestKey=crypto.randomUUID();retry.onclick=()=>act(async()=>{try{const r=await call('/attempts/'+exam.attemptId+'/retake',{requestKey});exam=r.exam;index=0;drafts.clear();render();}catch(error){window.QuestionActions?.message('Làm lại đề',error.message);}}).catch(()=>{});actions.append(retry);$('result').after(actions);}
  const pane=$('question-pane');
  const scratch=questionOnly?pane.querySelector('.practice-scratch'):null;if(scratch){const toggle=pane.querySelector('[data-scratch-toggle]');if(toggle)scratch.prepend(toggle);scratch.remove();}
  pane.innerHTML='<div class="practice-sticky-stack"><div class="practice-question-meta"><span class="tag sage">'+E(q.label)+' · '+(index+1)+' / '+exam.questions.length+'</span><span class="practice-time-badge" id="learning-timer" role="timer" aria-live="off"></span></div><div class="practice-question-text" tabindex="0" aria-label="Đề bài">'+QuestionFrame.prompt({...q,text:q.problem},{provider:'main',multiline:true,tag:'h2'})+'</div><div class="practice-answer-controls" id="answer-controls"></div><div class="practice-question-navigation"><button type="button" id="previous" class="btn outline">← Câu trước</button><button type="button" id="next" class="btn dark">Câu sau →</button></div></div>'+(exam.submitted?'':PracticeScratchpad.markup());
  if(scratch){pane.querySelector('.practice-scratch')?.replaceWith(scratch);}
  const prompt=pane.querySelector('.practice-question-text');
  if(q.nativePrompt)prompt.replaceChildren(nativePrompt(q));
  if(q.sourceImages?.length){const summary=el('details');summary.open=true;summary.append(el('summary','Đề bài bằng chữ'),el('p',q.problem));prompt.replaceChildren(el('h2',q.label+' — Câu hỏi phiên bản này'),summary,el('h3','Ảnh đối chiếu công thức và hình vẽ'));void sourceImages(q,prompt);}
  if(q.questionClarification&&!q.nativeSource){const clarification=el('p',q.questionClarification.replace(/^\d{4}-\d{2}-\d{2}:\s*/,'').replace(/^Người dùng xác nhận đề quy định/,'Đề quy định'));clarification.className='learning-notice';prompt.prepend(clarification);}
  if(q.editorialNote){const note=el('p','Bản biên tập: '+q.editorialNote);note.className='learning-notice';prompt.prepend(note);}
  if(!q.isBankQuestion&&q.sourceStatus!=='solved'){const note=el('p',q.missingSource?'Tài liệu sưu tầm thiếu nội dung câu này. Không tính điểm tự động; lời giải chỉ ghi tình trạng nguồn.':(q.sourceNote||'Câu này cần đối chiếu dữ kiện của tài liệu gốc. Bài làm được lưu, không chấm tự động.'));note.className='learning-notice';prompt.prepend(note);}
  const answer=$('answer-controls');
  if(q.answerFields){
   if(!q.isBankQuestion){const meta=pane.querySelector('.practice-question-meta'),source=el('span',q.originalLabel?'Gốc: '+q.originalLabel:'');source.className='school-original-label';if(q.originalLabel)meta.append(source);const title=q.section==='written'?'Phần 2 · Trình bày lập luận':'Phần 1 · Nhập đáp án';const section=el('p',title+(q.difficultyLabel?' · '+q.difficultyLabel:''));section.className='school-section-label';prompt.prepend(section);}
   if(q.answerInstruction){const hint=el('p',q.answerInstruction);hint.className='learning-notice';answer.append(hint);}
   const group=el('div');group.innerHTML=QuestionFrame.answerControls(q.writingOnly?{...q,answerFields:q.answerFields.filter(f=>f.kind==='explanation')}:q,exam.answers[index],{idPrefix:'school-native',firstId:'school-answer',disabled:exam.submitted});
   group.querySelectorAll('[data-native-answer-field]').forEach(input=>{input[input.tagName==='SELECT'?'onchange':'oninput']=()=>rememberField(q,input.dataset.nativeAnswerField,input.value);if(exam.submitted){const check=q.answerChecks?.find(c=>c.id===input.dataset.nativeAnswerField);if(check){const note=el('p',check.correct===null?'Đã lưu để chấm':check.correct?'Đáp án đúng':'Đáp án chưa đúng');note.className='school-field-check';input.closest('.native-answer-field').append(note);}}});
   answer.append(group);if(q.requiresExplanation||q.canSubmitExplanation)appendUploads(q,answer);
  }else if(q.responseMode==='choice'){
   const group=el('fieldset');group.className='answers';group.style.border='0';group.append(el('legend','Chọn một phương án'));
   for(const o of QuestionFrame.choices(q,{provider:'main'})){const label=el('label');label.className='answer';const input=document.createElement('input');input.type='radio';input.name='learning-answer';input.value=o.submitValue;input.checked=exam.answers[index]===o.submitValue;input.onchange=()=>remember(input.value);label.append(input,el('b',o.label),document.createTextNode(q.sourceImages?.length&&/^[ABCD]$/.test(o.text)?'Phương án trong đề gốc':o.text));group.append(label);}answer.append(group);if(q.legacyAnswerDisplay){const old=el('p','Bài đã nhập trước đây: '+q.legacyAnswerDisplay);old.className='learning-notice';answer.append(old);}
  }else if(q.responseMode==='essay'){
   const label=el('label','Trình bày bài làm của em');label.htmlFor='school-answer';answer.append(label);
   if(exam.submitted){const text=el('div',exam.answers[index]||'Em chưa nhập bài làm bằng chữ.');text.className='school-answer-readonly';answer.append(text);}
   else{const input=document.createElement('textarea');input.id='school-answer';input.className='school-essay-text';input.rows=14;input.maxLength=20000;input.placeholder='Em trình bày từng bước giải tại đây…';input.value=exam.answers[index]||'';input.oninput=()=>remember(input.value);answer.append(input);}
   appendUploads(q,answer);
  }else{
   const label=el('label',q.unit?'Đáp số ('+q.unit+')':'Đáp số');label.htmlFor='school-answer';const input=document.createElement('input');input.id='school-answer';input.className='school-short-answer';input.value=exam.answers[index]||'';input.maxLength=2000;input.autocomplete='off';input.oninput=()=>remember(input.value);answer.append(label,input);
  }
  if(exam.submitted){
   const detail=el('section');detail.className='school-solution '+(q.correct===null?'is-pending':q.correct?'is-correct':'is-wrong');detail.append(el('h3',q.aiFeedback?'Tự luận':q.correct===null?'Cần đối chiếu':q.correct?'Đáp số đúng':'Đáp số chưa đúng'));
   const toggle=el('button','Xem lời giải');toggle.type='button';toggle.className='btn outline';toggle.setAttribute('aria-expanded','false');const solution=el('div');solution.hidden=true;const solutionId='school-solution-'+index;solution.id=solutionId;toggle.dataset.solutionToggle=solutionId;toggle.setAttribute('aria-controls',solutionId);
   if((q.nativeLesson||q.solutionMode==='summary')&&window.StudySolution){solution.innerHTML=StudySolution.render(q,{reviewActions:false});}else{
   const thinking=el('section'),key=el('section'),steps=el('section');thinking.className='school-thinking';key.className='school-key';steps.className='school-detail';
   thinking.append(el('h4','Định hướng tư duy'),el('p','Em thử nghĩ: '+q.method+' giúp liên hệ những dữ kiện nào trong đề?'));key.append(el('h4','Điểm mấu chốt'),el('p',q.method));steps.append(el('h4','Bài giải chi tiết'));
   for(const s of q.steps)steps.append(el('p',s));steps.append(el('p','Đáp số: '+q.answer));for(const [i,r] of (q.rationales||[]).entries())steps.append(el('p',String.fromCharCode(65+i)+': '+r));solution.append(thinking,key,steps);}
   if(q.aiFeedback&&window.PracticeAI?.renderFeedback){const feedback=el('div');feedback.innerHTML=PracticeAI.renderFeedback(q.aiFeedback);solution.append(feedback);}
   toggle.onclick=()=>{solution.hidden=!solution.hidden;toggle.setAttribute('aria-expanded',String(!solution.hidden));toggle.textContent=solution.hidden?'Xem lời giải':'Ẩn lời giải';};detail.append(toggle,solution);answer.append(detail);if(window.QuestionActions){const actions=document.createElement('div');actions.innerHTML=QuestionActions.markup({provider:'school',attemptId:exam.attemptId,position:index+1},q);solution.append(actions);}void window.QuestionActions?.refreshNotices();
  }
  $('previous').onclick=()=>navigate(index-1);$('next').onclick=()=>navigate(index+1);progress();controls();
  document.getElementById('school-ai-feedback')?.remove();
  if(exam.submitted&&exam.aiAssessment&&window.PracticeAI){PracticeAI.bind($('school-runner'),exam,async()=>{const r=await call('/attempts/'+exam.attemptId);exam=r.exam;render();});}
  exam.index=index;if(!exam.submitted){PracticeScratchpad.mount('school:'+exam.attemptId+':'+(index+1));window.PracticeSession?.start({provider:'school',id:exam.attemptId,title:exam.title,exam,flush,onRecovered:render,persistCursor:()=>{cursorPending={position:index};return flush();},recover:draft=>{const previous=exam.answers;exam.answers=draft.answers;index=Number.isInteger(draft.index)?draft.index:index;exam.index=index;for(let i=0;i<exam.answers.length;i++)if(previous[i]!==exam.answers[i])drafts.set(i,exam.answers[i]);}});}else window.PracticeSession?.finish();window.PracticeLayout?.mount($('question-pane'));tick();history.replaceState(null,'','#'+exam.attemptId);
 }
 async function navigate(position){if(busy||!exam||position<0||position>=exam.questions.length||position===index)return;
  try{await flush();await window.PracticeScratchpad?.flush?.();}catch(error){say(error.message);return;}index=position;exam.index=index;uploadJob=null;window.PracticeSession?.backup();render(true);
  if(!exam.submitted){cursorPending={position};$('answer-save-status').textContent='Đang lưu…';flush().catch(error=>{$('answer-save-status').textContent='Chưa lưu được vị trí. Bản nháp được giữ trên thiết bị.';say(error.message);});}
 }
 async function upload(){
  const job=uploadJob,e=epoch;if(!job||job.position!==index){say('Hãy chọn ảnh cho câu tự luận hiện tại.');return;}if(job.file.size>2*1024*1024){say('Tệp tối đa 2 MB.');return;}
  await flush();if(exam.submitted)return;
  const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(job.file);});if(e!==epoch)throw new Error('Hồ sơ đã thay đổi.');
  const r=await call('/attempts/'+exam.attemptId+'/attachments',{position:job.position,filename:job.file.name,mime:job.file.type,data,revision:exam.revision,requestKey:job.key});exam=r.exam;uploadJob=null;render();say('Đã lưu tệp bài làm vào câu này.');
 }
 function years(preferred){
  const s=schools.find(s=>s.id===$('school').value);$('year').replaceChildren();for(const y of s?.years||[]){const o=el('option',String(y));o.value=y;$('year').append(o);}if((s?.years||[]).some(y=>String(y)===preferred))$('year').value=preferred;yearNote();
 }
 function yearNote(){const school=$('school').value,y=$('year').value,s=schools.find(s=>s.id===school),info=s?.availability?.[y],notes=s?.notices?.[y]||[];$('year-note').textContent=info?.exportableSource===false?'Chưa có đủ nguồn để xuất đề đầy đủ. '+info.sourceCompletenessNote:notes.length?[...new Set(notes)].join(' '):'Giữ đủ các câu nguồn; lời giải có ghi chú riêng khi dữ kiện cần đối chiếu.';$('official').disabled=busy;}
 $('school').onchange=()=>years();$('year').onchange=yearNote;
 async function sourceImages(q,target){
  const current=exam.attemptId,position=index,e=epoch;
  for(const name of q.sourceImages||[]){const box=el('div');box.className='school-source';const img=el('img');img.alt='Câu hỏi gốc — '+(q.originalLabel||q.label);const link=el('a','Mở ảnh câu hỏi lớn');link.target='_blank';link.rel='noopener';box.append(img,link);target.append(box);try{const url=await binary('/attempts/'+current+'/media/'+name);if(e!==epoch||exam?.attemptId!==current||index!==position){URL.revokeObjectURL(url);urls.delete(url);return;}img.src=url;link.href=url;}catch(error){box.append(el('p',error.message));}}
 }
 async function meta(){
  const credits=await api.request('member-entitlements?view=balance',undefined,{expectedFamilyContext:context}); const balance=credits.balances.exam_general; $('school-credits').replaceChildren(el('h2','Ví đề chung còn '+balance.remaining),el('p','Kỳ này: '+balance.monthly+' · Mua riêng: '+balance.purchased+'. Tạo bài thành công mới trừ 1 lượt; mở lại bài và tải lại PDF không trừ thêm. Đề và câu có số dư riêng.'));
  const r=await call('?view=options'),selected=$('school').value||new URLSearchParams(location.search).get('school'),year=$('year').value;schools=r.schools;$('selector').hidden=true;$('school').replaceChildren();for(const s of schools){const o=el('option',s.name);o.value=s.id;$('school').append(o);}if(schools.some(s=>s.id===selected))$('school').value=selected;years(year);
  $('history').replaceChildren();for(const h of r.history){const b=el('button',h.title+(h.submitted?' · Đã nộp':' · Đang làm'));b.className='btn outline';b.onclick=action(async()=>{if(exam&&!exam.submitted&&h.id!==exam.attemptId){window.PracticeSession?.guard('/de-theo-truong/#'+h.id);return;}await flush();const r=await call('/attempts/'+h.id);exam=r.exam;index=exam.index||0;render();});$('history').append(b);}
  $('profile').replaceChildren(el('p',r.profile.review),el('p',r.profile.blueprint.reference));for(const s of r.profile.statistics)$('profile').append(el('p',`${s.topic}: ${s.papers}/${s.totalPapers} đề độc lập, ${s.items} lượt câu/ý.`));
 }
 async function submit(){await flush();if(!exam||exam.submitted)return;const r=await call('/attempts/'+exam.attemptId+'/submit',{answers:exam.answers,revision:exam.revision});exam=r.exam;drafts.clear();render();await meta();say('Đã nộp bài.');}
 function tick(){if(!exam)return;const timer=$('learning-timer');if(!timer)return;if(exam.submitted){PracticeLayout.setTime(timer,'Đã nộp');return;}if(exam.runState==='paused'){PracticeLayout.setTime(timer,'Đã lưu nháp');return;}const remaining=Math.max(0,Math.floor((new Date(exam.dueAt)-Date.now())/1000));PracticeLayout.setTime(timer,'◷ '+Math.floor(remaining/60)+':'+String(remaining%60).padStart(2,'0'));if(remaining===0&&!busy&&Date.now()-lastAuto>10000){lastAuto=Date.now();act(submit).catch(()=>{});}}
 for(const kind of ['official','simulation'])$(kind).onclick=()=>act(async()=>{await flush();const signature=kind+':'+$('school').value+':'+$('year').value;if(!startRequest||startRequest.signature!==signature)startRequest={signature,key:crypto.randomUUID()};const r=await call('/start',{school:kind==='simulation'?'cau-giay':$('school').value,kind,year:kind==='official'?Number($('year').value):null,requestKey:startRequest.key});startRequest=null;exam=r.exam;index=exam.index||0;drafts.clear();render();say('Bài gõ được giữ trên thiết bị và lưu khi em rời câu.');}).catch(error=>UIControls.showExportError(error));
 async function saveAndExit(){await flush();await window.PracticeSession?.pause();window.PracticeSession?.finish();PracticeScratchpad.unmount();location.assign('/thi-thu/');}
 $('save').onclick=action(saveAndExit);
 $('submit').onclick=action(async()=>{await flush();if(exam.submitted)return;const missing=exam.questions.filter((q,i)=>!done(i)).length;$('submit-notice').textContent=missing?`Em còn ${missing} câu/ý chưa có bài làm. Ảnh và bài gõ sẽ được khóa khi nộp.`:'Bài gõ và ảnh đã lưu sẽ được khóa khi nộp.';$('submit-dialog').showModal();});
 $('continue').onclick=()=> $('submit-dialog').close();$('confirm-submit').onclick=()=>{$('submit-dialog').close();act(submit).catch(()=>{});};
 $('back').textContent='← Chọn đề khác';$('back').className='btn outline';$('back').onclick=()=>{if(!exam||exam.submitted){location.assign('/thi-thu/');return;}window.PracticeSession?.guard('/thi-thu/',{chooseExam:true});};
 for(const action of ['pdf','pdf-solutions'])$(action).onclick=()=>{act(async()=>{await flush();const url=await binary('/attempts/'+exam.attemptId+'/'+action),a=el('a');a.href=url;a.download='5BMath-'+exam.id+(action==='pdf-solutions'?'-loi-giai':'')+'.pdf';a.click();}).catch(()=>{});};
 document.addEventListener('practice-ai-online',()=>{if(exam?.submitted&&exam.aiAssessment)call('/attempts/'+exam.attemptId).then(r=>{exam=r.exam;render();}).catch(()=>{});});
 function clear(){window.PracticeAI?.stop();epoch++;ready=false;clearTimeout(timer);PracticeScratchpad.unmount();drafts.clear();cursorPending=null;exam=null;uploadJob=null;for(const u of urls)URL.revokeObjectURL(u);urls.clear();$('school-runner').hidden=true;$('selector').hidden=true;$('history').replaceChildren();$('question-pane').replaceChildren();$('submit-dialog').close();say('Hồ sơ đã thay đổi. Hãy tải lại trang.');}
 for(const e of ['family-access-invalidated','family-profile-changed','family-guest'])window.addEventListener(e,clear);
 window.addEventListener('hashchange',()=>{
  const id=location.hash.slice(1);if(!ready||!id||id===exam?.attemptId||!/^[a-f0-9]{32}$/.test(id))return;
  act(async()=>{await flush();const r=await call('/attempts/'+id);PracticeScratchpad.unmount();exam=r.exam;index=exam.index||0;drafts.clear();uploadJob=null;render();}).catch(()=>{if(exam)history.replaceState(null,'','#'+exam.attemptId);});
 });
 window.addEventListener('beforeunload',e=>{if(drafts.size||busy){e.preventDefault();e.returnValue='';}});setInterval(tick,1000);
 act(async()=>{await api.refresh({compact:true});context=api.familyContext;ready=true;await meta();$('chooser').prepend(Object.assign(el('a','Về Luyện tập để chọn nội dung / Trường / Năm thi'),{href:'/thi-thu/',className:'btn dark'}));say('Chọn đề ở trang Luyện tập hoặc mở lại bài trong lịch sử.');const id=location.hash.slice(1);if(/^[a-f0-9]{32}$/.test(id)){const r=await call('/attempts/'+id);exam=r.exam;index=exam.index||0;render();}else location.replace('/thi-thu/');}).catch(()=>{});
})();
