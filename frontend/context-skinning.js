'use strict';
(() => {
  const $ = id => document.getElementById('context-'+id);
  const api = PlatformAPI;
  let current, busy=false, createKey, storageKey;
  function clearPrivate() {
    current=null; $('question').hidden=true; $('solution').hidden=true; $('next-wrap').hidden=true; $('history-wrap').hidden=true;
    $('solution').replaceChildren(); $('prompt').textContent=''; $('answer').value='';
    message('Hồ sơ đã thay đổi. Đang tải lại phiên học…');
  }
  for(const event of ['family-access-invalidated','family-profile-changed','family-guest']) window.addEventListener(event,clearPrivate);
  const text = (tag, value) => { const node=document.createElement(tag); node.textContent=value; return node; };
  function message(value) { $('status').textContent=value; }
  function pending(value) {
    busy=value;
    for(const id of ['start','submit','next']) { $(id).disabled=value; $(id).setAttribute('aria-busy',String(value)); }
  }
  function historyEntry(question) {
    if($('history').querySelector('[data-id="'+question.id+'"]'))return;
    const item=document.createElement('li'), link=text('a',question.theme+' · '+(question.correct?'Đúng':'Cùng ôn lại'));
    item.dataset.id=question.id;link.href='?id='+encodeURIComponent(question.id);item.append(link);$('history').prepend(item);
    while($('history').children.length>20)$('history').lastElementChild.remove();
    $('history-wrap').hidden=false;
  }
  function saved(value) {
    try { if(value) sessionStorage.setItem(storageKey,value); else sessionStorage.removeItem(storageKey); } catch (_) {}
  }
  function show(question) {
    current=question;
    $('welcome').hidden=true; $('question').hidden=false;
    $('theme').textContent=question.theme;
    $('prompt').textContent=question.prompt;
    document.querySelector('#context-math-visual')?.remove();
    if(question.visual&&window.VisualManipulatives){const v=document.createElement('div');v.id='context-math-visual';$('prompt').after(v);window.VisualManipulatives.mount(v,question.visual,async()=>{await PlatformAPI.request('learning-journey/assistance',{provider:'context',id:question.id});});}
    $('unit').textContent=question.unit;
    $('form').hidden=question.submitted;
    $('answer').value=question.submitted?question.answer:'';
    $('result').textContent=question.submitted ? (question.correct ? 'Đúng rồi! Em cùng xem lại cách làm nhé.' : 'Đáp số đúng là '+question.correctAnswer+' '+question.unit+'. Em cùng xem cách làm nhé.') : '';
    $('solution').replaceChildren(); $('solution').hidden=!question.submitted;
    $('next-wrap').hidden=!question.submitted;
    if(question.submitted) {
      historyEntry(question);
      for(const section of question.sections) {
        const block=text('section',''); block.className='context-section '+section.key;
        block.append(text('h2',section.title));
        if(section.text) block.append(text('p',section.text));
        if(section.steps) { const list=document.createElement('ol'); for(const step of section.steps) list.append(text('li',step)); block.append(list); }
        if(section.key==='detail') {
          const d=question.diagram, figure=document.createElement('figure'),bar=document.createElement('div');
          figure.className='context-diagram'; bar.className='context-bar';
          figure.append(text('figcaption','Có ban đầu: '+d.total+' '+d.unit));
          for(const [name,value,label] of [['removed',d.removed,'Đã bớt'],['remaining',d.remaining,'Còn lại']]) {
            const part=text('span',''); part.className=name; part.style.flexGrow=String(value); part.style.flexBasis='0'; bar.append(part);
          }
          bar.setAttribute('aria-hidden','true');
          figure.append(bar,text('p','Đã bớt: '+d.removed+' '+d.unit+' · Còn lại: '+d.remaining+' '+d.unit)); block.append(figure);
        }
        $('solution').append(block);
      }
      message('Em đã nộp đáp số: '+question.answer+' '+question.unit+'.');
    } else message('Đọc kỹ câu chuyện rồi nhập đáp số của em.');
    history.replaceState(null,'','?id='+encodeURIComponent(question.id));
  }
  async function create() {
    if(busy)return;
    pending(true);
    if(!createKey) { createKey=crypto.randomUUID(); saved(createKey); }
    try {
      const result=await api.request('context-skinning/questions',{requestKey:createKey});
      createKey=null; saved(null); show(result.question); $('prompt').scrollIntoView({block:'nearest'}); $('answer').focus({preventScroll:true});
    } catch(error) { message(error.message); }
    finally { pending(false); }
  }
  $('start').onclick=create; $('next').onclick=create;
  $('form').onsubmit=async event => {
    event.preventDefault(); if(busy||!current||current.submitted)return;
    const answer=$('answer').value.trim(); if(!answer)return;
    pending(true);
    try { show((await api.request('context-skinning/questions/'+current.id+'/submit',{answer})).question); }
    catch(error) { message(error.message); }
    finally { pending(false); }
  };
  window.addEventListener('pageshow',event=>{if(event.persisted)location.reload();});
  async function start() {
    pending(true);
    try {
      const session=await api.refresh({compact:true});
      if(!session.authenticated) { message('Em hãy đăng nhập tài khoản gia đình và chọn hồ sơ con lớp 2 để luyện.'); return; }
      if(session.familyParent) { message('Hãy chọn hồ sơ con lớp 2 để bắt đầu.'); return; }
      storageKey='5bmath.context.create.'+api.familyContext+'.'+(session.account?.id||'');
      try { createKey=sessionStorage.getItem(storageKey); } catch (_) {}
      const metadata=await api.request('context-skinning');
      if(metadata.available===false){message(metadata.learnerGrade!==2?'Bài luyện này dành cho lớp 2. Hãy chọn đúng hồ sơ con.':'Bài luyện đang được cập nhật. Em có thể chọn nội dung khác để học tiếp.');return;}
      for(const item of [...metadata.history].reverse())historyEntry(item);
      const id=new URLSearchParams(location.search).get('id');
      if(id) { if(!/^[a-f0-9]{32}$/.test(id))throw new Error('Mã câu hỏi không hợp lệ.'); show((await api.request('context-skinning/questions/'+id)).question); }
      else if(metadata.current) { createKey=null;saved(null);show(metadata.current); }
      else if(metadata.available) { $('welcome').hidden=false; message('Chào '+(session.name||'em')+'! Mỗi câu chuyện là một lần luyện tập.'); }
      else message(metadata.learnerGrade!==2?'Bài luyện này dành cho lớp 2. Hãy chọn đúng hồ sơ con.':'Bài luyện đang được cập nhật.');
    } catch(error) { message(error.message); }
    finally { pending(false); }
  }
  start();
})();
