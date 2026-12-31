/* practice: extracted behavior; state and cross-feature services supplied explicitly. */
(function(global){'use strict';
function create(ctx){
const cursors=new Map(),confirmed=new Map();
const fingerprint=item=>JSON.stringify([item.answer,item.explanation??null]);
function draftIdentity(exam,position){return JSON.stringify([PlatformAPI.snapshot.account?.id,exam.id,position]);}
function scheduleDraft(){clearTimeout(ctx.draftTimer);if(ctx.examDrafts.size)ctx.draftTimer=setTimeout(()=>{if(!document.hidden)flushExamDrafts({},false).catch(()=>{});},10000);}
function examOptions(scope,search='') {
        const lessons=ctx.lessonList(),options=scope==='weekly'?[['','Tổng hợp đến hiện tại'],...Array.from({length:ctx.week()},(_,i)=>{
            const list=lessons.filter(l=>l.week===i+1);return ['week-'+(i+1),'Tuần '+(i+1)+' : '+(list.map(l=>l.title).join(' · ')||'Đang biên soạn'),!list.length];
        })]:[...new Map(lessons.map(l=>[l.topic,[l.topic,l.title.replace(/^Ôn tập: /,'')]])).values()];
        return options.filter(([,label])=>!search||label.toLocaleLowerCase('vi').includes(search.toLocaleLowerCase('vi'))).map(([value,label,disabled])=>`<option value="${ctx.escape(value)}" ${disabled?'disabled':''}>${ctx.escape(label)}</option>`).join('');
    }

function hasResponse(exam,q){if(exam.aiEligible&&q.isEssay)return Boolean(String(exam.explanations?.[q.id]??'').trim()||q.attachments?.length);return Boolean((ctx.questionFrame.fields(q).length?ctx.questionFrame.answerComplete(q,exam.answers[q.id]):String(exam.answers[q.id]??'').trim())||String(exam.explanations?.[q.id]??'').trim()||q.attachments?.length);}
function cleanExamTitle(value){return String(value||'').replace(/\s*(?:[·—-]\s*)?(?:5B-[A-F0-9]{6,}|RETAKE-[a-f0-9]+)\s*$/,'');}
function getExam() {
        return ctx.state.exams[ctx.query('id') || ctx.state.activeExam];
    }

function rememberExamAnswer(input) {
        const exam=getExam();if(!exam||exam.submittedAt)return;
        const position=Number(input.dataset.position),qid=input.dataset.questionId;
        const question=exam.questions.find(q=>String(q.id)===String(qid));
        const answer=input.dataset.nativeAnswerField&&question?ctx.questionFrame.serializeField(question,exam.answers[qid],input.dataset.nativeAnswerField,input.value):input.value;
        if(ctx.live){const key=draftIdentity(exam,position);if(!confirmed.has(key))confirmed.set(key,JSON.stringify([exam.answers[qid]||'',exam.aiEligible&&question?.isEssay?exam.explanations?.[qid]||'':null]));}
        exam.answers[qid]=answer;
        if(!ctx.live){ctx.save();updateExamProgress(exam);return;}
        ctx.examDrafts.set(exam.id+':'+position,{id:exam.id,position,answer,...(exam.aiEligible&&exam.questions.find(q=>q.id===qid)?.isEssay?{explanation:exam.explanations?.[qid]||''}:{}),owner:PlatformAPI.snapshot.account?.id});
        const item=ctx.examDrafts.get(exam.id+':'+position);if(item&&!ctx.draftSaving&&fingerprint(item)===confirmed.get(draftIdentity(exam,position)))ctx.examDrafts.delete(exam.id+':'+position);scheduleDraft();
        window.PracticeSession?.backup();
        updateExamProgress(exam);
        const status=document.querySelector('#answer-save-status');if(status)status.textContent='Đã giữ trên thiết bị · Lưu khi rời câu';

    }

function bindNativeAnswers(){const exam=getExam();if(!exam||exam.submittedAt)return;const question=exam.questions[exam.index||0];document.querySelectorAll('[data-native-answer-field]').forEach(input=>{input.dataset.position=String((exam.index||0)+1);input.dataset.questionId=String(question.id);input[input.tagName==='SELECT'?'onchange':'oninput']=()=>rememberExamAnswer(input);});}
function rememberExamExplanation(input){
 const exam=getExam();if(!exam?.aiEligible||exam.submittedAt||!exam.questions.find(q=>q.id===input.dataset.questionId)?.isEssay)return;
 const qid=input.dataset.questionId,position=Number(input.dataset.position),key=draftIdentity(exam,position);if(!confirmed.has(key))confirmed.set(key,JSON.stringify([exam.answers[qid]||'',exam.explanations?.[qid]||'']));(exam.explanations??={})[qid]=input.value;
 ctx.examDrafts.set(exam.id+':'+position,{id:exam.id,position,answer:exam.answers[qid]||'',explanation:input.value,owner:PlatformAPI.snapshot.account?.id});
 const item=ctx.examDrafts.get(exam.id+':'+position);if(!ctx.draftSaving&&fingerprint(item)===confirmed.get(key))ctx.examDrafts.delete(exam.id+':'+position);scheduleDraft();
 window.PracticeSession?.backup();const status=document.querySelector('#answer-save-status');if(status)status.textContent='Đã giữ trên thiết bị · Lưu khi rời câu';

}
function bindEssayFiles(){
 const exam=getExam();if(!exam?.aiEligible)return;
 const owner=PlatformAPI.snapshot.account?.id,id=exam.id,valid=()=>PlatformAPI.snapshot.account?.id===owner&&getExam()?.id===id;
 const change=async(path,body)=>{await flushExamDrafts();if(!valid())return;const r=await PlatformAPI.request('practice-ai/exams/'+id+'/files'+path,{...body,revision:exam.revision||0},{owner});if(valid()){ctx.state.exams[id]=r.exam;ctx.refresh();}};
 const upload=document.querySelector('#wallet-essay-upload');if(upload)upload.onclick=async()=>{upload.disabled=true;try{const f=document.querySelector('#wallet-essay-file').files[0];if(!f||f.size>2*1024*1024)throw Error('Chọn JPG, PNG, WebP hoặc PDF tối đa 2 MB.');const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('Không đọc được tệp. Hãy chọn lại.'));reader.readAsDataURL(f);});if(!valid())return;await change('',{position:(exam.index||0)+1,filename:f.name,mime:f.type,data,requestKey:crypto.randomUUID()});}catch(error){ctx.host.toast(error.message);}finally{if(upload.isConnected)upload.disabled=false;}};
 document.querySelectorAll('[data-wallet-file-remove]').forEach(button=>button.onclick=async()=>{button.disabled=true;try{await change('/'+button.dataset.walletFileRemove+'/remove',{});}catch(error){ctx.host.toast(error.message);}finally{if(button.isConnected)button.disabled=false;}});
 document.querySelectorAll('[data-wallet-file-view]').forEach(button=>button.onclick=async()=>{button.disabled=true;try{const response=await fetch('/api/v1/practice-ai/exams/'+id+'/files/'+button.dataset.walletFileView,{credentials:'same-origin',headers:{'X-Family-Context':PlatformAPI.familyContext},cache:'no-store'});if(!response.ok)throw Error('Chưa tải được tệp bài làm.');const blob=await response.blob();if(!valid())return;const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=blob.type==='application/pdf'?'bai-lam.pdf':'bai-lam';a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);}catch(error){ctx.host.toast(error.message);}finally{if(button.isConnected)button.disabled=false;}});
}
function recoverExamDraft(exam,draft){
 const previous=exam.answers,old=exam.explanations||{};exam.answers=draft.answers;exam.explanations=draft.explanations||{};if(Number.isInteger(draft.index))exam.index=draft.index;
 for(const q of exam.questions){const key=q.id;if(previous[key]!==exam.answers[key]||old[key]!==exam.explanations[key])ctx.examDrafts.set(exam.id+':'+Number(key),{id:exam.id,position:Number(key),answer:exam.answers[key]||'',...(exam.aiEligible&&q.isEssay?{explanation:exam.explanations[key]||''}:{}),owner:PlatformAPI.snapshot.account?.id});}
}
function updateExamProgress(exam) {
        const done=q=>hasResponse(exam,q);
        const progress=document.querySelector('#learning-answered');if(progress)progress.textContent=exam.questions.filter(done).length+' / '+exam.questions.length+' câu đã trả lời';
        document.querySelectorAll('[data-question]').forEach(nav=>{const i=Number(nav.dataset.question),answered=done(exam.questions[i]);nav.classList.toggle('done',answered);nav.setAttribute('aria-label','Câu '+(i+1)+(answered?' · Đã trả lời':' · Chưa trả lời'));});
    }

async function flushExamDrafts(options={},includeScratch=true) {
        const pending=new Map(ctx.examDrafts),pendingCursors=new Map(cursors),previous=ctx.draftSaving;
        if(!ctx.learnerBackgroundAllowed()){clearTimeout(ctx.draftTimer);if(ctx.examDrafts.size||cursors.size)throw Error('Hồ sơ đã thay đổi. Bản nháp trên thiết bị vẫn được giữ.');return;}
        clearTimeout(ctx.draftTimer);

        const task=(async()=>{
            if(previous)await previous;
            for(const [key,item]of pending){
                if(!ctx.examDrafts.has(key))continue;

                if(item.owner!==PlatformAPI.snapshot.account?.id){ctx.examDrafts.delete(key);continue;}
                try{const exam=ctx.state.exams[item.id];const result=await PlatformAPI.request('exams/'+item.id+'/answers',{position:item.position,answer:item.answer,...(item.explanation!==undefined?{explanation:item.explanation}:{}),revision:exam?.revision??0},{...options,owner:item.owner});if(exam&&Number.isInteger(result.exam?.revision))exam.revision=result.exam.revision;if(exam)confirmed.set(JSON.stringify([item.owner,exam.id,item.position]),fingerprint(item));window.PracticeSession?.backup();}
                catch(error){const status=document.querySelector('#answer-save-status');if(status)status.textContent='Chưa lưu được. Hãy thử lại trước khi rời bài.';throw error;}
                if(ctx.examDrafts.get(key)===item)ctx.examDrafts.delete(key);
            }
            for(const [id,item]of pendingCursors){if(!cursors.has(id))continue;await PlatformAPI.request('exams/'+id+'/cursor',{position:item.position},{...options,owner:item.owner});if(cursors.get(id)===item)cursors.delete(id);}
            if(!options.keepalive&&includeScratch)await ctx.PracticeScratchpad?.flush?.(options);
            const status=document.querySelector('#answer-save-status');if(status)status.textContent=ctx.examDrafts.size?'Đã giữ trên thiết bị · Lưu khi rời câu':'Đã lưu';
        })();
        ctx.draftSaving=task;try{await task;}finally{if(ctx.draftSaving===task)ctx.draftSaving=null;}
    }

function persistExamCursor(){
 const exam=getExam();if(!ctx.live||!exam||exam.submittedAt)return Promise.resolve();
 cursors.set(exam.id,{position:exam.index||0,owner:PlatformAPI.snapshot.account?.id});
 return flushExamDrafts();
}
async function navigateExam(position){
 const exam=getExam();if(!exam||exam.submittedAt||position<0||position>=exam.questions.length||position===exam.index)return;
 try{await flushExamDrafts();await ctx.PracticeScratchpad.flush?.();}catch(error){ctx.host.toast(error.message);return;}
 if(exam!==getExam()||exam.submittedAt)return;exam.index=position;window.PracticeSession?.backup();ctx.save();
 paintQuestion();
 if(ctx.live)persistExamCursor().catch(error=>{const status=document.querySelector('#answer-save-status');if(status)status.textContent='Chưa lưu được vị trí. Bản nháp được giữ trên thiết bị.';ctx.host.toast(error.message);});
}
function paintQuestion(){
 const exam=getExam(),old=document.querySelector('.practice-sticky-stack');if(!exam||!old)return;
 const template=document.createElement('template');template.innerHTML=views.testing();
 // Keep the page, sidebar and scroll position. Only replace the changed question.
 ctx.PracticeScratchpad.unmount();
 const scratch=document.querySelector('.practice-scratch');
 old.replaceWith(template.content.querySelector('.practice-sticky-stack'));
 if(scratch)scratch.replaceWith(template.content.querySelector('.practice-scratch'));
 document.querySelectorAll('[data-question]').forEach(node=>{const current=Number(node.dataset.question)===(exam.index||0);node.classList.toggle('current',current);node.setAttribute('aria-current',current?'step':'false');});
 ctx.bindExamInputs();ctx.PracticeScratchpad.mount('main:'+exam.id+':'+((exam.index||0)+1));global.PracticeLayout?.mount();updateExamProgress(exam);
}

function practiceCreateButton(label,action,category){
        const create=ctx.button(label,action,'dark','arrow');
        if(!ctx.live)return ctx.canUse(category)?create:ctx.link('Nâng cấp gói','upgrade');
        const ready=PlatformAPI.snapshot.questionBankReady!==false;
        if(!ready && category!=='school')return ctx.button(label,action,'dark','arrow','disabled aria-disabled="true"');
        const standard=ctx.canUse(category);
        return `<div data-main-practice-create data-standard-allowed="${standard}" ${standard?'':'hidden'}>${create}</div>`;
    }

let practiceData=null,practiceLevel='advanced',practiceMode='general',practicePending=null,practiceBusy=false;
let practiceBankStatus='idle',practiceLoadRevision=0;
if(ctx.browser)global.addEventListener('question-wallet-updated',event=>{if(practiceData?.studentId===event.detail.wallet?.studentId){practiceData.balances=event.detail.wallet.balances;updatePractice();}});
const levelKind=level=>level==='advanced'?'question_advanced':'question_thinking';
const sourceCount=(level,topic)=>{
 const kind=practiceData.kindCounts?.[levelKind(level)];
 if(kind)return Number(topic?kind.topics?.[topic]||0:kind.count||0);
 return (level==='advanced'?['0','+1','+2']:['+3','+3+']).reduce((n,l)=>n+(topic?practiceData.levelCounts[l]?.topics?.[topic]||0:practiceData.levelCounts[l]?.count||0),0);
};
function walletLeft(kind){return practiceData?.balances?.[kind]?.remaining??0;}
function examCard(exam,submitted,school=false){
 const href=school?'/de-theo-truong/#'+encodeURIComponent(exam.id):ctx.href(submitted?'results':'testing',{id:exam.id});
 const remaining=Number.isFinite(exam.remainingMs)?' · Còn '+Math.ceil(exam.remainingMs/60000)+' phút':'';
 return `<a class="practice-exam-card list-row" href="${ctx.escape(href)}" data-practice-confirm="${submitted?'review':'resume'}" data-exam-title="${ctx.escape(exam.title)}"${school&&!submitted?' data-school-pending':''}>${ctx.tile('file','peach')}<div><strong>${ctx.escape(exam.title)}</strong><small>${submitted?'Đã nộp':exam.runState==='paused'?'Đã lưu nháp':'Đang làm'}${submitted?'':remaining}</small></div>${submitted&&exam.aiStatus?ctx.badge(ctx.escape(exam.aiStatus.label),'sand'):submitted&&Number.isFinite(exam.score)?ctx.badge(new Intl.NumberFormat('en',{maximumFractionDigits:2,useGrouping:false}).format(exam.score)+'/10','sage'):'<span class="practice-card-arrow" aria-hidden="true">›</span>'}</a>`;
}
function bindPracticeCards(same){
 document.querySelectorAll('[data-practice-confirm]').forEach(card=>card.onclick=event=>{
  if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey||event.button)return;
  event.preventDefault();event.stopPropagation();if(!same())return;
  const review=card.dataset.practiceConfirm==='review',title=review?'Xem lại đề':'Làm tiếp đề';
  ctx.host.showModal(`<h2 class="modal-title">${title}</h2><p>${review?'Em muốn xem lại bài đã làm này?':'Em muốn tiếp tục đề đang làm dở này?'}</p><p><strong>${ctx.escape(card.dataset.examTitle)}</strong></p><div class="actions"><button type="button" class="btn outline" id="practice-confirm-cancel">Hủy bỏ</button><button type="button" class="btn dark" id="practice-confirm-agree">Đồng ý</button></div>`);
  const dialog=document.querySelector('#modal');document.querySelector('#practice-confirm-cancel').onclick=()=>dialog.close();
  document.querySelector('#practice-confirm-agree').onclick=()=>{if(!same())return dialog.close();dialog.close();location.assign(card.href);};
 });
}
function practiceMarkup(){
 const select=(id,label)=>`<label class="field"><span>${label}</span><select id="${id}"><option value="">Đang tải…</option></select></label>`;
 const make=(id,label)=>`<button type="button" class="btn dark" id="${id}" aria-disabled="true">${label}</button>`;

 return `${ctx.intro('Luyện tập','Chọn nội dung, làm đề và xem lại lời giải.',ctx.badge('Khối '+ctx.grade(),'sage'))}
 <section class="layout-completed-history layout-pending-history" id="practice-pending" aria-label="Tiếp tục đề đang làm"><div class="section-head"><h2>Đề đang làm</h2><button type="button" class="btn outline layout-history-expand" id="practice-pending-expand" aria-expanded="false" aria-controls="question-history-pending" hidden>Xem tất cả ${ctx.icon('chevron',16)}</button></div><div id="question-history-pending" aria-label="Các đề đang làm">Đang tải…</div></section>
 <div class="grid3 exam-types practice-wallet-cards" data-practice-wallet>

 <section class="card card-pad" data-practice-card="content"><div class="layout-card-heading">${ctx.tile('book')}<h2>Ôn theo chuyên đề</h2></div><p class="practice-wallet" id="content-wallet" role="status">Đang tải số dư…</p>
 ${ctx.field('Phạm vi','exam-scope',[['weekly','Theo chương trình SGK'],['topic','Chuyên đề nâng cao']])}
 ${select('exam-topic','Nội dung')}<fieldset class="practice-levels" id="practice-levels" hidden><legend>Độ khó</legend>${[['advanced','Nâng Cao'],['thinking','Tư Duy']].map(([level,label])=>`<button class="btn outline" type="button" data-practice-level="${level}" aria-pressed="${level===practiceLevel}" aria-disabled="true">${label}</button>`).join('')}<p id="practice-level-description" role="status">Nâng Cao · Rèn cách giải các bài toán vận dụng.</p></fieldset>
 <label class="field"><span>Số câu muốn xuất</span><input id="practice-count" type="number" min="1" max="100" step="1" value="3" inputmode="numeric" required></label>${make('practice-create-content','Xuất đề theo nội dung')}</section>
 <section class="card card-pad" data-practice-card="official"><div class="layout-card-heading">${ctx.tile('file','peach')}<h2>Luyện đề sưu tầm</h2><span class="layout-exam-free-tag">Free</span></div><div class="layout-form-pair">${select('practice-official-school','Trường')}${select('practice-official-year','Năm thi')}</div>${make('practice-create-official','Xuất đề sưu tầm')}</section>
 <section class="card card-pad" data-practice-card="advanced"><div class="layout-card-heading">${ctx.tile('zap','lavender')}<h2>Luyện đề nâng cao</h2></div><p class="practice-wallet" id="advanced-wallet" role="status">Đang tải số dư…</p>
 <div class="practice-levels practice-exam-modes" role="group" aria-label="Loại đề nâng cao">${[['general','Đề tổng hợp'],['school','Đề theo trường']].map(([mode,label])=>`<button type="button" class="btn outline" data-practice-mode="${mode}" aria-pressed="${practiceMode===mode}">${label}</button>`).join('')}</div>
 <div data-practice-mode-panel="general"${practiceMode==='general'?'':' hidden'}><p>Đề luyện tổng hợp 10 câu.</p>${make('practice-create-general','Xuất đề tổng hợp')}</div>
 <div data-practice-mode-panel="school"${practiceMode==='school'?'':' hidden'}><p>Luyện theo cấu trúc trường mục tiêu.</p>${select('exam-school','Trường')}${make('practice-create-bank-school','Xuất đề theo trường')}<button type="button" class="btn outline" id="practice-bank-retry" hidden>Thử lại</button></div></section></div>
 <p id="practice-error" role="alert"></p><section class="card card-pad" id="main-purchased-exams" hidden></section>
 <section class="layout-completed-history"><div class="section-head"><h2>Đề đã làm</h2><button type="button" class="btn outline layout-history-expand" id="practice-history-expand" aria-expanded="false" aria-controls="question-history-completed" hidden>Xem tất cả ${ctx.icon('chevron',16)}</button></div><div id="question-history-completed" aria-label="Các đề đã làm">Đang tải…</div></section>
 <section class="card card-pad practice-lookup"><h2>Tra cứu câu hỏi</h2>${ctx.link('Tra cứu mã câu hỏi','lookup','outline','search')}</section>`;
}
function practiceHint(button,message,event){
 document.querySelector('.practice-lock-hint')?.remove();const hint=document.createElement('span');hint.className='practice-lock-hint';hint.setAttribute('role','status');hint.textContent=message;document.body.append(hint);
 const rect=button.getBoundingClientRect(),x=event?.clientX||rect.left,y=event?.clientY||rect.bottom;
 hint.style.left=Math.max(8,Math.min(innerWidth-hint.offsetWidth-8,x))+'px';hint.style.top=Math.max(8,Math.min(innerHeight-hint.offsetHeight-8,y+10))+'px';setTimeout(()=>hint.remove(),5000);
}
function practiceOptions(){
 const scope=document.querySelector('#exam-scope');if(!scope||!practiceData)return;
 const select=document.querySelector('#exam-topic'),old=select.value;
 const list=scope.value==='weekly'?practiceData.sgk.topics:practiceData.advancedTopics;
 select.innerHTML='<option value="">Tất cả nội dung</option>'+list.map(t=>`<option value="${ctx.escape(t.id)}">${ctx.escape(t.title)}</option>`).join('');
 if([...select.options].some(o=>o.value===old))select.value=old;
}
function practiceReasons(){
 if(!practiceData)return {content:'Đang tải hồ sơ.',general:'Đang tải hồ sơ.',official:'Đang tải danh mục.', 'bank-school':'Đang tải hồ sơ.'};
 const q=id=>document.querySelector('#'+id),count=Number(q('practice-count').value);
 return {content:!Number.isInteger(count)||count<1||count>100?'Chọn số câu nguyên từ 1 đến 100.':'',general:'',official:!q('practice-official-school').value||!q('practice-official-year').value?'Chọn Trường và Năm thi.':'','bank-school':!q('exam-school').value?'Chọn trường để xuất đề.':''};
}
function practiceIssueError(error){global.UIControls.showExportError(error);}
function updatePractice(){
 const q=id=>document.querySelector('#'+id);if(!q('content-wallet')||!practiceData)return;
 const sgk=q('exam-scope').value==='weekly',kind=levelKind(practiceLevel),n=Number(q('practice-count').value);
 q('content-wallet').textContent=sgk?'Không giới hạn':`Ví Nâng Cao: ${walletLeft('question_advanced')} câu · Ví Tư Duy: ${walletLeft('question_thinking')} câu`;
 q('advanced-wallet').textContent=`Ví đề chung: ${walletLeft('exam_general')} lượt · Ví đề theo trường: ${walletLeft('exam_school')} lượt`;
 document.querySelectorAll('[data-practice-mode]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.practiceMode===practiceMode)));
 document.querySelectorAll('[data-practice-mode-panel]').forEach(panel=>{panel.hidden=panel.dataset.practiceModePanel!==practiceMode;});
 q('practice-levels').hidden=sgk;
 q('practice-bank-retry').hidden=true;
 q('practice-level-description').textContent=practiceLevel==='thinking'?'Tư Duy · Chốt chặn điểm 10.':'Nâng Cao · Rèn cách giải các bài toán vận dụng.';
 document.querySelectorAll('[data-practice-level]').forEach(b=>{b.setAttribute('aria-disabled',String(practiceBusy));b.setAttribute('aria-pressed',String(b.dataset.practiceLevel===practiceLevel));});
 const reasons=practiceReasons();for(const [type,id] of [['content','practice-create-content'],['general','practice-create-general'],['official','practice-create-official'],['bank-school','practice-create-bank-school']]){
  const b=q(id);b.setAttribute('aria-disabled',String(practiceBusy||Boolean(reasons[type])));b.dataset.lockReason=reasons[type];

 }
}
function confirmPracticeWallet(quote,same){
 return new Promise(resolve=>{
  const e=ctx.escape;
  ctx.host.showModal(`<h2 class="modal-title">Xác nhận xuất đề</h2><p><strong>${e(quote.label)}</strong></p><dl class="practice-wallet-confirm"><dt>Số dư hiện tại</dt><dd>${quote.balance} ${e(quote.unit)}</dd><dt>Sử dụng</dt><dd>${quote.quantity} ${e(quote.unit)}</dd><dt>Số dư còn lại</dt><dd>${quote.remaining} ${e(quote.unit)}</dd></dl><div class="actions"><button type="button" class="btn outline" id="practice-wallet-cancel">Hủy bỏ</button><button type="button" class="btn dark" id="practice-wallet-agree">Đồng ý</button></div>`);
  const dialog=document.querySelector('#modal');
  dialog.addEventListener('close',()=>resolve(false),{once:true});
  document.querySelector('#practice-wallet-cancel').onclick=()=>dialog.close();
  document.querySelector('#practice-wallet-agree').onclick=event=>{event.currentTarget.disabled=true;resolve(same());dialog.close();};
  document.querySelector('#practice-wallet-cancel').focus();
 });
}
async function loadPurchasedPractice(){
 const root=document.querySelector('[data-practice-wallet]');if(!root||!ctx.live)return;
 const revision=++practiceLoadRevision;
 root.setAttribute('aria-busy','true');
 const owner=PlatformAPI.snapshot.account?.id,csrf=PlatformAPI.snapshot.csrf,context=PlatformAPI.familyContext;
 const same=()=>revision===practiceLoadRevision&&root.isConnected&&owner===PlatformAPI.snapshot.account?.id&&csrf===PlatformAPI.snapshot.csrf&&context===PlatformAPI.familyContext;
 const request=(path,body)=>PlatformAPI.request(path,body,{owner,expectedCsrf:csrf,expectedFamilyContext:context});
 const q=id=>document.querySelector('#'+id);
 bindPracticeCards(same);
 root.querySelectorAll('[data-practice-mode]').forEach(button=>button.onclick=()=>{if(practiceBusy)return;practiceMode=button.dataset.practiceMode;practicePending=null;updatePractice();});
 try{
  practiceData=PlatformAPI.takePracticeCatalogue?.()??await request('practice-options');if(!same())return;
  practiceData.bankSchools=[];practiceBankStatus='idle';
  practiceBusy=false;root.removeAttribute('aria-busy');
  if(practiceData.signupTrial){const notice=document.createElement('p');notice.className='practice-trial-notice';notice.textContent='VIP+ dùng thử · Hết hạn: '+new Date(practiceData.signupTrial.endsAt).toLocaleString('vi-VN')+'.';root.prepend(notice);}
  const schoolOptions=practiceData.schools.map(s=>`<option value="${ctx.escape(s.id)}">${ctx.escape(s.name)}</option>`).join('')||'<option value="">Chưa có trường phù hợp</option>';
  q('practice-official-school').innerHTML=schoolOptions;q('exam-school').innerHTML=practiceData.schools.map(s=>`<option value="${ctx.escape(s.bankId||s.id)}">${ctx.escape(s.name)}</option>`).join('')||'<option value="">Chưa có trường phù hợp</option>';
  const years=()=>{const s=practiceData.schools.find(s=>s.id===q('practice-official-school').value);q('practice-official-year').innerHTML=(s?.years||[]).map(y=>`<option value="${y}">${y}</option>`).join('')||'<option value="">Chưa có năm thi</option>';};years();practiceOptions();updatePractice();
  q('exam-scope').onchange=event=>{event.stopPropagation();q('exam-topic').value='';practiceOptions();practicePending=null;updatePractice();};
  for(const id of ['exam-topic','practice-count','practice-official-year','exam-school'])q(id).onchange=()=>{practicePending=null;updatePractice();};
  q('practice-count').oninput=()=>{practicePending=null;updatePractice();};q('practice-official-school').onchange=()=>{years();practicePending=null;updatePractice();};
  root.querySelectorAll('[data-practice-level]').forEach(b=>b.onclick=()=>{if(practiceBusy)return;practiceLevel=b.dataset.practiceLevel;practicePending=null;updatePractice();});
  async function issue(type,event){
   const b=event.currentTarget;if(practiceBusy)return;const reason=practiceReasons()[type];if(reason){practiceHint(b,reason,event);return;}
   let path='practice-exports',body;
   if(type==='content'){const sgk=q('exam-scope').value==='weekly';body={kind:sgk?'sgk':levelKind(practiceLevel),count:Number(q('practice-count').value),topic:q('exam-topic').value,};}
   else if(type==='general')body={kind:'exam_general',count:10};
   else if(type==='bank-school'){if(practiceData.signupTrial&&!practiceData.signupTrial.policyVersion.startsWith('family-signup-vip-plus-20261224-v2'))body={kind:'exam_school',count:10,school:q('exam-school').value};else{path='school-exams/bank-start';body={school:q('exam-school').value};}}
   else if(type==='school'&&practiceData.signupTrial)body={kind:'exam_school',count:10,school:q('exam-school').value};
   else{path='school-exams/start';const official=type==='official';body={kind:official?'official':'simulation',school:q(official?'practice-official-school':'exam-school').value,year:official?Number(q('practice-official-year').value):null};}
   const signature=JSON.stringify(body);if(!practicePending||practicePending.signature!==signature)practicePending={signature,path,type,body:{...body,requestKey:crypto.randomUUID()}};
   practiceBusy=true;updatePractice();const originalLabel=b.textContent;b.disabled=true;b.textContent='Đang kiểm tra…';q('practice-error').textContent='';let committing=false;
   try{
    const pending=practicePending;
    if(!pending.checked){
     const preview=await request('practice-export-check',{target:path,criteria:body});if(!same()||practicePending!==pending)return;
     if(type!=='official'&&body.kind!=='sgk'){
     const accepted=await confirmPracticeWallet(preview.quote,same);if(!same()||practicePending!==pending)return;
     if(!accepted){practicePending=null;return;}
     pending.body.walletConfirmation=preview.quote;
     }
     pending.checked=true;
    }
    committing=true;b.textContent='Đang xuất đề…';
    const response=await request(path,pending.body);if(!same())return;practicePending=null;if(path.startsWith('school-exams/'))location.assign('/de-theo-truong/#'+response.exam.attemptId);else openCreatedExam(response.exam);}
   catch(error){
    const uncertain=error?.code==='REQUEST_TIMEOUT'||error?.name==='TypeError'||error?.status>=500;
    if(same()&&committing&&uncertain&&practicePending?.signature===signature){
     b.textContent='Đang tìm đề…';
     for(let attempt=0;attempt<3&&same();attempt++){
      if(attempt)await new Promise(resolve=>setTimeout(resolve,1000));
      if(!same())return;
      try{const receipt=await request('practice-export-receipt',{target:path,criteria:body,requestKey:practicePending.body.requestKey});if(!same())return;if(receipt.found){practicePending=null;location.assign(receipt.destination);return;}}catch(recovery){if(recovery.status===401||recovery.status===403)return;}
     }
     error=new Error('Máy chủ chưa trả kết quả kịp. Lựa chọn của em được giữ. Khi em thử lại, hệ thống sẽ kiểm tra đề đã tạo trước.');error.name='ExportPendingError';
    }
    if(same()&&(committing||practicePending?.signature===signature)){if(error.status>=400&&error.status<500)practicePending=null;practiceIssueError(error);}
   }
   finally{if(same()){practiceBusy=false;b.disabled=false;b.textContent=originalLabel;updatePractice();}}
  }
  for(const type of ['content','official','general','bank-school'])q('practice-create-'+type).onclick=event=>issue(type,event).catch(error=>{if(same()){practiceBusy=false;q('practice-error').textContent=error.message;updatePractice();}});

  const historyHost=document.querySelector('#question-history-pending');
  if(historyHost){const observer=new IntersectionObserver(entries=>{if(!same()){observer.disconnect();return;}if(entries.some(e=>e.isIntersecting)){observer.disconnect();window.QuestionActions?.loadHistory();}},{rootMargin:'120px'});observer.observe(historyHost);}
  if(window.FamilyCart){const host=q('main-purchased-exams');host.hidden=false;const observer=new IntersectionObserver(entries=>{if(!same()){observer.disconnect();return;}if(entries.some(e=>e.isIntersecting)){observer.disconnect();request('premium/purchases').then(r=>{if(same())FamilyCart.mountPurchasedExams(host,r.purchases,openCreatedExam);}).catch(()=>{});}},{rootMargin:'120px'});observer.observe(host);}

 }catch(error){if(same()){root.removeAttribute('aria-busy');q('practice-error').textContent='Chưa tải được số dư. '+error.message;const retry=document.createElement('button');retry.className='btn outline';retry.type='button';retry.textContent='Tải lại số dư';retry.onclick=()=>{retry.remove();loadPurchasedPractice();};q('practice-error').append(retry);}}
}

function openCreatedExam(exam){
        ctx.state.exams[exam.id]=exam;
        ctx.state.activeExam=exam.id;
        ctx.go('testing',{id:exam.id});
    }

async function quotePurchasedExam(criteria){
        const panel=document.querySelector('#main-purchased-practice'),owner=PlatformAPI.snapshot.account?.id;
        if(!panel||panel.getAttribute('aria-busy')==='true'||!owner)return;
        panel.setAttribute('aria-busy','true');
        try{
            const quote=await PlatformAPI.request('exams/quote',criteria,{owner});
            if(!panel.isConnected||ctx.currentRoute!=='exams')return;
            const purchased=quote.purchased;
            const unit=purchased.sku==='questions-100'?'câu luyện tập':'lượt tạo đề tự chọn';
            const body={...criteria,requestKey:ctx.uid(),quoteId:quote.quoteId,confirmPurchased:true};
            ctx.host.showModal(`<form id="confirm-purchased-exam"><h2 class="modal-title">Xác nhận dùng lượt đã mua</h2><p>Tạo đề ${criteria.count} câu sẽ dùng <strong>${Number(purchased.quantity)} ${unit}</strong>.</p><p>Số dư sau khi tạo đề còn <strong>${Number(purchased.remainingAfter)} ${unit}</strong>.</p><p role="alert" data-purchased-exam-error></p><div class="actions"><button class="btn dark" type="submit">Xác nhận tạo đề</button><button class="btn outline" type="button" data-cancel-purchased-exam>Quay lại</button></div></form>`);
            const form=document.querySelector('#confirm-purchased-exam'),dialog=form.closest('dialog'),submit=form.querySelector('[type=submit]');
            const cancel=form.querySelector('[data-cancel-purchased-exam]');
            cancel.onclick=()=>dialog.close();
            form.onsubmit=async event=>{
                event.preventDefault();
                if(submit.disabled||!panel.isConnected)return;
                submit.disabled=cancel.disabled=true;
                const feedback=form.querySelector('[data-purchased-exam-error]');
                feedback.textContent='';
                let stale=false;
                try{
                    const {exam}=await PlatformAPI.request('exams',body,{owner});
                    if(panel.isConnected){dialog.close();openCreatedExam(exam);}
                }catch(error){
                    if(error.name==='AbortError'||!form.isConnected)return;
                    stale=error.status===409;
                    feedback.textContent=error.message+(stale?' Quay lại để kiểm tra và xác nhận lại số lượt.':'');
                }finally{submit.disabled=stale;cancel.disabled=false;}
            };
        }finally{panel.removeAttribute('aria-busy');}
    }

async function createExam({topic = '', count = 10, difficulty = 0, maxWeek, week:exactWeek, category, school} = {}) {
        if(ctx.live){
            const criteria={topic,count,difficulty,maxWeek,week:exactWeek,category:category||(topic||maxWeek!==undefined?'content':'combined'),school};
            const funding=document.querySelector('#exam-funding')?.value;
            if(funding&&criteria.category==='school')throw new Error('Lượt đã mua dùng cho Ôn theo nội dung hoặc Đề tổng hợp. Hãy chọn lại nguồn lượt để luyện đề theo trường.');
            if(funding){
                const fundedCount=Number(document.querySelector('#main-funded-count')?.value)||count;
                if(criteria.category==='combined'&&fundedCount!==10)throw new Error('Đề tổng hợp dùng 10 câu. Em chọn 10 câu hoặc tạo đề 3 câu trong Ôn theo nội dung.');
                return quotePurchasedExam({...criteria,count:fundedCount,funding});
            }
            const {exam}=await PlatformAPI.request('exams',{...criteria,requestKey:ctx.uid()});
            openCreatedExam(exam);return;
        }
        ctx.consumeLocal(category||(topic||maxWeek!==undefined?'content':'combined'));
        maxWeek = maxWeek ?? 35;
        const previous = Object.values(ctx.state.exams).at(-1);
        const questions = ctx.content.generate({grade:ctx.grade(),topic,count,difficulty,maxWeek},previous?.questions.map(question => question.id));
        const id = ctx.uid();
        const startedAt = Date.now();
        const exam = {
            id, code:'5B-' + id.replaceAll('-','').slice(0,8).toUpperCase(),
            title: topic ? 'Ôn luyện · ' + questions[0].topicTitle : 'Thi thử tổng hợp',
            grade:ctx.grade(), questions, answers:{}, index:0, startedAt,
            expiresAt:startedAt + (count === 3 ? 10 : 30) * 60000,
        };
        ctx.state.exams[id] = exam;
        ctx.state.activeExam = id;
        ctx.save();
        ctx.go('testing',{id});
    }

async function finishExam(exam) {
        const binding=ctx.live?{owner:PlatformAPI.snapshot.account?.id,expectedFamilyContext:PlatformAPI.familyContext,expectedCsrf:PlatformAPI.snapshot.csrf}:null;
        try{await flushExamDrafts();}catch(error){ctx.host.toast(error.message);return;}
        if(ctx.live){
            if(ctx.submitting)return;
            ctx.submitting=true;
            try {
                const result=await PlatformAPI.request('exams/'+exam.id+'/submit',{revision:ctx.state.exams[exam.id]?.revision??exam.revision??0},binding);
                if(!result.exam||String(result.exam.id)!==String(exam.id)||!result.exam.submittedAt)throw new Error('Chưa xác nhận được kết quả nộp bài. Em hãy kiểm tra lại.');
                ctx.state.exams[exam.id]=result.exam;
                ctx.state.activeExam=result.exam.id;
                window.PracticeSession?.finish();
                await ctx.go('results',{id:exam.id},binding);
            }catch(error){ctx.host.toast(error.message);}finally{ctx.submitting=false;}
            return;
        }
        ctx.load();
        const saved = ctx.state.exams[exam.id];
        if (!saved || saved.submittedAt) {
            if (saved) ctx.go('results',{id:saved.id});
            return;
        }
        saved.correct = saved.questions.filter(question => ctx.isCorrect(question,saved.answers[question.id])).length;
        saved.score = Math.round(saved.correct / saved.questions.length * 100) / 10;
        saved.duration = Math.floor((Math.min(Date.now(),saved.expiresAt) - saved.startedAt) / 1000);
        saved.submittedAt = new Date().toISOString();
        ctx.save();
        ctx.go('results',{id:saved.id});
    }

function requestSubmit() {
        const exam = getExam();
        if (!exam || exam.submittedAt) return;
        const missing = exam.questions.filter(question => !hasResponse(exam,question)).length;
        ctx.host.showModal(`<h2 class="modal-title">Nộp bài thi thử?</h2><p>${missing ? 'Em còn ' + missing + ' câu chưa trả lời. Câu trống được tính 0 điểm.' : 'Em đã trả lời toàn bộ câu hỏi.'}</p><div class="actions"><button class="btn outline" id="learning-continue" type="button">Làm tiếp</button><button class="btn dark" id="learning-confirm-submit" type="button">Nộp bài</button></div>`);
        document.querySelector('#learning-continue').onclick = () => document.querySelector('#modal').close();
        document.querySelector('#learning-confirm-submit').onclick = () => {
            document.querySelector('#modal').close();
            finishExam(exam);
        };
    }
const views = {
exams() { return practiceMarkup(); },

testing() {
            const exam=getExam();if(!exam)return ctx.intro('Làm đề','Chọn một đề để bắt đầu.')+ctx.link('Chọn cách luyện','exams');if(exam.submittedAt)return ctx.views.results();
            const index=Math.min(exam.index||0,exam.questions.length-1),question=exam.questions[index],count=exam.questions.filter(q=>hasResponse(exam,q)).length;
            const choice=question.responseMode==='choice'||!question.responseMode&&exam.responseMode==='choice';
            const answer=exam.aiEligible&&question.isEssay?'':ctx.questionFrame.fields(question).length?ctx.questionFrame.answerControls(question,exam.answers[question.id],{idPrefix:'exam-native',saveStatus:true}):question.isEssay?(question.hasFinalAnswer?ctx.answerInput(exam.answers[question.id]??'',false,question.answerKind):''):choice?'<div class="answers">'+ctx.questionFrame.choices(question,{provider:'main'}).map(option=>'<label class="answer"><input type="radio" name="learning-answer" value="'+ctx.escape(option.submitValue)+'" '+(exam.answers[question.id]===option.submitValue?'checked':'')+'><b>'+option.label+'</b><span>'+(global.SgkMath?SgkMath.text(typeof question.answer==='number'?ctx.content.format(Number(option.submitValue)):option.text):ctx.escape(option.text))+'</span></label>').join('')+'</div>':ctx.answerInput(exam.answers[question.id]??'',false,question.answerKind);
            return ctx.button('← Chọn đề khác','choose-exam','outline')+ctx.intro(cleanExamTitle(exam.title),'Khối '+exam.grade)+'<div class="grid-wide"><section class="card card-pad question practice-content-section"><div class="practice-sticky-stack"><div class="practice-question-meta">'+ctx.badge('Câu '+(index+1)+' / '+exam.questions.length,'sage')+'<span class="practice-time-badge" id="learning-timer" role="timer" aria-live="off">'+ctx.icon('clock')+' '+ctx.timeLeft(exam.expiresAt)+'</span></div><div class="practice-question-text" tabindex="0" aria-label="Đề bài">'+ctx.questionFrame.prompt(question,{provider:'main',renderBlocks:blocks=>ctx.rich(blocks,exam.assets),renderText:ctx.escape})+'</div><div class="practice-answer-controls">'+answer+(exam.aiEligible&&question.isEssay||choice?'<p id="answer-save-status" role="status"></p>':'')+(exam.aiEligible&&question.isEssay?'<details class="wallet-essay-input" open><summary>Trình bày hoặc nộp bài giải tự luận</summary><p>AI chấm dựa trên bài trình bày hoặc ảnh/PDF em nộp. Em cần viết các bước giải; bỏ trống được tính 0 điểm.</p><label class="field"><span>Cách giải của em</span><textarea id="exam-explanation" rows="8" maxlength="20000" placeholder="Em trình bày từng bước tại đây…">'+ctx.escape(exam.explanations?.[question.id]||'')+'</textarea></label><label class="field"><span>Ảnh hoặc PDF bài làm (tối đa 2 MB/tệp)</span><input id="wallet-essay-file" type="file" accept="image/jpeg,image/png,image/webp,application/pdf"></label><button id="wallet-essay-upload" class="btn outline" type="button">Nộp tệp bài làm</button><ul>'+(question.attachments||[]).map(f=>'<li>'+ctx.escape(f.filename)+' <button type="button" class="btn outline" data-wallet-file-view="'+f.id+'">Xem tệp</button> <button type="button" class="btn outline" data-wallet-file-remove="'+f.id+'">Xóa tệp</button></li>').join('')+'</ul></details>':'')+'</div><div class="practice-question-navigation">'+ctx.button('Câu trước','previous','outline','back',index===0?'disabled':'')+ctx.button('Câu sau','next','dark','arrow',index===exam.questions.length-1?'disabled':'')+'</div></div>'+ctx.PracticeScratchpad.markup()+'</section><aside class="card card-pad self-start"><h2>Phiếu làm bài</h2><p id="learning-answered">'+count+' / '+exam.questions.length+' câu đã trả lời</p><div class="question-grid">'+exam.questions.map((item,n)=>'<button type="button" data-question="'+n+'" class="'+(n===index?'current ':'')+(hasResponse(exam,item)?'done':'')+'" aria-current="'+(n===index?'step':'false')+'" aria-label="Câu '+(n+1)+(hasResponse(exam,item)?' · Đã trả lời':' · Chưa trả lời')+'">'+(n+1)+'</button>').join('')+'</div><div class="practice-export-actions">'+ctx.button('Lưu bài','save-exam','outline')+ctx.button('Nộp bài','submit-exam','dark','check')+(ctx.browser&&ctx.live&&PlatformAPI.snapshot.practiceExport?.enabled&&typeof PracticeExport!=='undefined'?PracticeExport.button('main',exam.id):'')+'</div></aside></div>';
        },
results() {
            const exam=getExam();if(!exam?.submittedAt)return ctx.intro('Kết quả','Chưa có kết quả cho đề này.')+ctx.link('Về luyện tập','exams');
            if(exam.legacy)return ctx.intro('Kết quả đã lưu',exam.title)+'<section class="card card-pad"><h2>'+exam.score+' / 10 điểm</h2><p>Bản ghi cũ giữ điểm và ngày làm. Em có thể xem lại đề mẫu ban đầu.</p><a class="btn outline" href="/de-thi-thu-toan-vao-lop-6/">Mở đề mẫu</a></section>';
            return ctx.intro('Kết quả',cleanExamTitle(exam.title))+'<section class="result-band sage"><div class="score-circle"><strong>'+(Number.isFinite(exam.score)?new Intl.NumberFormat('en',{maximumFractionDigits:2,useGrouping:false}).format(exam.score):'…')+'<span>/10</span></strong><small>Điểm của em</small></div><div><h2>'+(exam.aiAssessment?ctx.escape(exam.aiAssessment.label):'Đã chấm xong!')+'</h2><p>'+(exam.aiAssessment?'Phần trả lời ngắn: '+exam.correct+' câu đúng':exam.correct+' / '+exam.questions.length+' câu đúng')+' · Thời gian '+ctx.timeText(exam.duration)+'</p><div class="actions">'+(exam.canRetake===false?'':ctx.button('Làm lại đề này','retake-exam','dark'))+ctx.link('Tạo đề khác','exams','outline')+'</div></div></section>'+ctx.heading('Xem lại câu hỏi')+'<label class="review-filter"><input type="checkbox" id="review-incorrect"> Xem lại câu sai</label><div class="solution-list">'+exam.questions.map((q,i)=>{const correct=q.aiFeedback?null:typeof q.correct==='boolean'?q.correct:ctx.isCorrect(q,exam.answers[q.id]);return '<article class="card card-pad solution '+(correct===null?'is-pending':correct?'is-correct':'is-wrong')+'" data-review-correct="'+correct+'"><h3 class="solution-question-title">Câu '+(i+1)+' - '+(correct===null?'Tự luận':correct?'Đúng':'Sai')+'</h3><div>'+(ctx.live&&q.prompt?ctx.questionFrame.prompt(q,{provider:'main',renderBlocks:blocks=>ctx.rich(blocks,exam.assets)}):'<p>'+ctx.escape(q.text)+'</p>')+'</div>'+(q.writingOnly?'':'<p>Em trả lời: '+ctx.escape(ctx.questionFrame.answerDisplay(q,exam.answers[q.id]))+'</p>')+(exam.explanations?.[q.id]?'<p><strong>Cách giải của em:</strong></p><div class="wallet-essay-readonly">'+ctx.escape(exam.explanations[q.id])+'</div>':'')+(q.attachments||[]).map(f=>'<p>'+ctx.escape(f.filename)+' <button type="button" class="btn outline" data-wallet-file-view="'+f.id+'">Xem tệp</button></p>').join('')+'<button type="button" class="solution-inline-toggle" data-solution-toggle="main-solution-'+i+'" aria-expanded="false" aria-controls="main-solution-'+i+'">Xem lời giải</button><div id="main-solution-'+i+'" hidden>'+(ctx.studySolution?ctx.studySolution.render(q,{reviewActions:false,renderBlocks:blocks=>ctx.rich(blocks,exam.assets,true)}):ctx.solutionView.answer(q.answer,'Đáp án')+(ctx.live&&q.solution?ctx.rich(q.solution,exam.assets,true):'<ol>'+q.steps.map(step=>'<li>'+ctx.solutionView.text(step)+'</li>').join('')+'</ol>'))+(global.PracticeAI?.renderFeedback?global.PracticeAI.renderFeedback(q.aiFeedback):'')+(ctx.browser&&global.QuestionActions?global.QuestionActions.markup({provider:'main',attemptId:exam.id,position:i+1},q):'')+'</div></article>';}).join('')+'</div>';
        }
};
const actions = {
'retake-exam':async()=>{
            const exam=getExam();if(!exam?.submittedAt)return;
            if(ctx.live){try{const result=await PlatformAPI.request('exams/'+encodeURIComponent(exam.id)+'/retake',{requestKey:ctx.uid()});openCreatedExam(result.exam);}catch(error){global.QuestionActions?.message('Làm lại đề',error.message);}return;}
            const id=ctx.uid(),started=Date.now(),duration=Math.max(60000,exam.expiresAt-exam.startedAt);ctx.state.exams[id]={...exam,id,rootExamId:exam.rootExamId||exam.id,index:0,startedAt:started,expiresAt:started+duration,submittedAt:null,score:null,correct:null,answers:{}};ctx.state.activeExam=id;ctx.save();ctx.go('testing',{id});
        },
'create-exam':() => createExam({difficulty:Number(document.querySelector('#exam-difficulty').value)}),
'create-topic':()=>{const value=document.querySelector('#exam-topic').value;return createExam(document.querySelector('#exam-scope').value==='weekly'?{maxWeek:ctx.week(),week:value?Number(value.replace('week-','')):undefined,category:'content'}:{topic:value,category:'content'});},
'create-school':()=>{const school=document.querySelector('#exam-school').value;if(ctx.browser){global.location.assign('/de-theo-truong/?school='+encodeURIComponent(school));return;}return createExam({category:'school',school});},
previous() { navigateExam(Math.max(0,getExam().index-1)); },
next() { navigateExam(Math.min(getExam().questions.length-1,getExam().index+1)); },
 'choose-exam':()=>{
 const exam=getExam();if(!exam||exam.submittedAt){ctx.go('exams');return;}
 ctx.host.showModal('<h2 class="modal-title">Chọn đề khác?</h2><p>Lưu nháp bài hiện tại để chọn đề khác?</p><p id="choose-exam-error" role="alert"></p><div class="actions"><button type="button" class="btn outline" id="choose-exam-cancel">Hủy bỏ</button><button type="button" class="btn dark" id="choose-exam-agree">Đồng ý</button></div>');
 const dialog=document.querySelector('#modal'),agree=dialog.querySelector('#choose-exam-agree'),cancel=dialog.querySelector('#choose-exam-cancel');
 cancel.onclick=()=>dialog.close();agree.onclick=async()=>{agree.disabled=cancel.disabled=true;try{await ctx.actions['save-exam']();dialog.close();}catch(error){dialog.querySelector('#choose-exam-error').textContent='Chưa lưu được bài. '+error.message;}finally{agree.disabled=cancel.disabled=false;}};
},
'save-exam':async()=>{await flushExamDrafts();if(ctx.live)await window.PracticeSession?.pause();else ctx.save();window.PracticeSession?.finish();ctx.go('exams');},
'submit-exam':requestSubmit
};
return {navigateExam,paintQuestion,persistExamCursor,views,actions,examOptions,getExam,rememberExamAnswer,bindNativeAnswers,rememberExamExplanation,recoverExamDraft,bindEssayFiles,updateExamProgress,flushExamDrafts,practiceCreateButton,loadPurchasedPractice,openCreatedExam,quotePurchasedExam,createExam,finishExam,requestSubmit};
}
const api={create};(global.LearningFeatures??={})['practice']=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
