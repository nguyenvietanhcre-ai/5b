'use strict';
(() => {
  const panels=[...document.querySelectorAll('.grade-panel')],tabs=[...document.querySelectorAll('[data-grade]')];
  const checked=new Map();let grade=1;
  const canonical=value=>{
    const text=String(value).normalize('NFC').trim().replace(/\s+/g,' ').toLocaleLowerCase('vi');
    const numeric=text.replace(/\s/g,'').replace(',','.');
    const fraction=numeric.match(/^([+-]?\d+)\/([+-]?\d+)$/);
    if(fraction&&Number(fraction[2])!==0)return Number(fraction[1])/Number(fraction[2]);
    if(/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(numeric))return Number(numeric);
    return text;
  };
  function progress(){
    const cards=[...document.querySelector(`#lop-${grade}`).querySelectorAll('.question')];
    const done=cards.filter(q=>checked.has(q.dataset.id)).length,correct=cards.filter(q=>checked.get(q.dataset.id)===true).length;
    document.querySelector('#progress').textContent=`Lớp ${grade} · Đã kiểm tra ${done}/10 câu · Đúng ${correct} câu`;
  }
  function select(g,update=true){
    grade=g>=1&&g<=5?g:1;
    panels.forEach(p=>p.hidden=p.id!==`lop-${grade}`);
    tabs.forEach(t=>{if(Number(t.dataset.grade)===grade)t.setAttribute('aria-current','page');else t.removeAttribute('aria-current');});
    if(update)history.replaceState(null,'',`#lop-${grade}`);
    progress();
  }
  tabs.forEach(t=>t.addEventListener('click',event=>{event.preventDefault();select(Number(t.dataset.grade));}));
  window.addEventListener('hashchange',()=>select(Number(location.hash.match(/^#lop-([1-5])$/)?.[1]||1),false));
  document.querySelectorAll('.answer-form').forEach(form=>{
    form.addEventListener('submit',event=>{
      event.preventDefault();const card=form.closest('.question'),id=card.dataset.id;
      const value=form.querySelector('input[type=radio]')?form.querySelector('input:checked')?.value:form.querySelector('.typed').value;
      const feedback=form.querySelector('.feedback');
      if(!value?.trim()){feedback.textContent='Em hãy nhập hoặc chọn đáp án trước nhé.';feedback.className='feedback';return;}
      const actual=canonical(value),expected=canonical(form.dataset.answer);
      const correct=typeof actual==='number'&&typeof expected==='number'?Math.abs(actual-expected)<1e-9:actual===expected;
      checked.set(id,correct);feedback.className='feedback '+(correct?'correct':'incorrect');
      feedback.textContent=correct?'Đúng rồi!':'Chưa đúng. Em có thể quan sát hình và thử lại.';
      progress();
    });
  });
  function print(solutions){
    document.body.classList.toggle('print-solutions',solutions);
    const opened=[...document.querySelectorAll('.solution')].map(d=>[d,d.open]);
    if(solutions)opened.forEach(([d])=>d.open=true);
    const restore=()=>{opened.forEach(([d,open])=>d.open=open);document.body.classList.remove('print-solutions');};
    window.addEventListener('afterprint',restore,{once:true});window.print();
  }
  document.querySelector('#print-questions').addEventListener('click',()=>print(false));
  document.querySelector('#print-solutions').addEventListener('click',()=>print(true));
  select(Number(location.hash.match(/^#lop-([1-5])$/)?.[1]||new URLSearchParams(location.search).get('lop')||1),false);
})();
