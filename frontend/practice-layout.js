'use strict';
(() => {
  let stop=()=>{};
  function unmount(){stop();stop=()=>{};}
  function mount(root=document.querySelector('.practice-content-section')){
    unmount();if(!root)return;
    const stack=root.querySelector('.practice-sticky-stack');if(!stack)return;
    let frame=0;
    const measure=()=>{
      frame=0;if(!root.isConnected)return;
      const height=Math.min(innerHeight,window.visualViewport?.height||innerHeight);
      root.style.setProperty('--practice-visible-height',height+'px');
      const budget=Math.max(140,Math.min(height*.5,height-100));
      const natural=[...stack.children].reduce((sum,node)=>sum+node.scrollHeight+12,0);
      root.classList.toggle('practice-question-only',Boolean(stack.querySelector('.answers,.pilot-options,[data-answer-choice]'))&&natural>budget);
    };
    const queue=()=>{if(!frame)frame=requestAnimationFrame(measure);};
    const observer=new ResizeObserver(queue);observer.observe(root);observer.observe(stack);
    addEventListener('resize',queue);window.visualViewport?.addEventListener('resize',queue);measure();
    stop=()=>{observer.disconnect();cancelAnimationFrame(frame);removeEventListener('resize',queue);window.visualViewport?.removeEventListener('resize',queue);};
  }
  function setTime(node,value){
    if(!node)return;let text=node.querySelector('[data-practice-time-value]');
    if(!text){const icon=node.querySelector('svg')||document.createElementNS('http://www.w3.org/2000/svg','svg');if(!icon.hasAttribute('viewBox')){icon.setAttribute('viewBox','0 0 24 24');icon.setAttribute('width','16');icon.setAttribute('height','16');icon.setAttribute('fill','none');icon.setAttribute('stroke','currentColor');icon.setAttribute('stroke-width','2');icon.setAttribute('aria-hidden','true');icon.innerHTML='<circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 2"></path>';}
      text=document.createElement('span');text.dataset.practiceTimeValue='';node.replaceChildren(icon,text);}
    text.textContent=value;
  }
  window.PracticeLayout={mount,unmount,setTime};
})();
