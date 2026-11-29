'use strict';
(() => {
  const $=id=>document.getElementById(id), api=PlatformAPI, text=(tag,value)=>{const e=document.createElement(tag);e.textContent=value;return e;};
  let question=null, pending={}, busy=false, selected=null, requestKey=null;
  function clear(){ question=null; pending={}; selected=null; requestKey=null; $('question').hidden=true; $('solution').hidden=true; $('next-wrap').hidden=true; $('choices').replaceChildren(); $('status').textContent='Hồ sơ đã thay đổi. Hãy tải lại trang.'; }
  for(const event of ['family-access-invalidated','family-profile-changed','family-guest']) window.addEventListener(event,clear);
  function diagram(d){
    $('diagram').replaceChildren(); if(!d)return;
    const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg');
    svg.setAttribute('viewBox','0 0 320 230'); svg.setAttribute('role','img'); svg.setAttribute('aria-label',`Hình chữ nhật dài ${d.length} cm, rộng ${d.width} cm`); svg.style.maxWidth='320px'; svg.style.width='100%';
    const rect=document.createElementNS(ns,'rect'); const height=180*d.width/d.length;
    for(const [k,v] of Object.entries({x:70,y:35,width:180,height,fill:'#FFF9ED',stroke:'#1F6248','stroke-width':3}))rect.setAttribute(k,v);
    const a=document.createElementNS(ns,'text');a.setAttribute('x','160');a.setAttribute('y','24');a.setAttribute('text-anchor','middle');a.textContent=d.length+' cm';
    const b=document.createElementNS(ns,'text');b.setAttribute('x','65');b.setAttribute('y',String(40+height/2));b.setAttribute('text-anchor','end');b.textContent=d.width+' cm';
    svg.append(rect,a,b);$('diagram').append(svg);
  }
  function show(q){
    question=q;selected=q.core;$('question').hidden=false;$('type').textContent=q.title;$('prompt').textContent=q.prompt;$('unit').textContent=q.unit;diagram(q.diagram);
    $('form').hidden=q.submitted;$('answer').value='';$('solution').replaceChildren();$('solution').hidden=!q.submitted;$('next-wrap').hidden=!q.submitted;
    $('result').textContent=q.submitted?(q.correct?'Đúng rồi! Em cùng xem cách làm nhé.':`Đáp số đúng là ${q.correctAnswer} ${q.unit}.`):'';
    if(q.submitted){delete pending[q.core];for(const s of q.sections){const box=text('section','');box.className='context-section';box.append(text('h2',s.title));if(s.text)box.append(text('p',s.text));if(s.steps){const list=document.createElement('ol');for(const step of s.steps)list.append(text('li',step));box.append(list);} $('solution').append(box);} $('status').textContent='Đã nộp đáp án.';}
    else {pending[q.core]=q;$('status').textContent='Đọc kỹ đề và nhập một số.';}
  }
  async function create(core){if(busy)return;busy=true; selected=core;
    if(pending[core]){show(pending[core]);busy=false;return;}
    if(!requestKey)requestKey=crypto.randomUUID();
    try{const r=await api.request('geometry-pilot/questions',{core,requestKey});requestKey=null;show(r.question);}catch(e){$('status').textContent=e.message;}finally{busy=false;}}
  $('form').onsubmit=async e=>{e.preventDefault();if(busy||!question)return;busy=true;try{show((await api.request('geometry-pilot/questions/'+question.id+'/submit',{answer:$('answer').value.trim()})).question);}catch(err){$('status').textContent=err.message;}finally{busy=false;}};
  $('next').onclick=()=>create(selected);
  (async()=>{try{const s=await api.refresh({compact:true});if(!s.authenticated||s.familyParent){$('status').textContent='Hãy đăng nhập gia đình và chọn hồ sơ con để luyện.';return;}
    const meta=await api.request('geometry-pilot');if(meta.available===false){$('status').textContent=meta.notice;return;}pending=meta.pending;
    for(const [id,title] of Object.entries(meta.cores)){const b=text('button',title);b.type='button';b.className='btn dark';b.style.margin='0 0.5rem 0.5rem 0';b.onclick=()=>{requestKey=null;create(id);};$('choices').append(b);}
    $('status').textContent='Chọn một dạng toán để bắt đầu.';
  }catch(e){$('status').textContent=e.message;}})();
})();
