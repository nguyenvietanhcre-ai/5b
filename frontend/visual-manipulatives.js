(function(global){'use strict';
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
 const button=(label,action)=>{const b=global.UIControls?global.UIControls.create(document,label,{className:'outline'}):node('button',label,'btn outline');b.type='button';b.onclick=action;return b;};
 function mount(host,spec,onUse=async()=>{}){
  if(!host||!spec)return;host.replaceChildren();host.classList.add('math-visual');
  const open=button('Mở đồ dùng trực quan',async()=>{open.disabled=true;try{await onUse();draw();}catch(e){open.disabled=false;message.textContent=e.message;}}),message=node('p','','journey-status');message.setAttribute('role','status');
  host.append(open,message);
  function draw(){
   host.replaceChildren();let mode=spec.type,step=0;
   const heading=node('h3','Cùng thao tác với hình'),description=node('p'),modes=node('div',undefined,'journey-actions'),picture=node('div',undefined,'math-picture'),controls=node('div',undefined,'journey-actions'),equation=node('p','','math-equation');
   equation.setAttribute('aria-live','polite');picture.setAttribute('role','img');host.append(heading,description,modes,picture,equation,controls);
   if(mode!=='geometry')for(const [key,label]of [['sticks','Que tính'],['objects','Nhóm vật'],['numberline','Trục số']])modes.append(button(label,()=>{mode=key;render();}));
   controls.append(button('Lùi một bước',()=>{step=Math.max(0,step-1);render();}),button('Thêm một bước',()=>{step=Math.min(mode==='geometry'?spec.count:spec.b,step+1);render();}),button('Làm từ đầu',()=>{step=0;render();}));
   function render(){
    picture.replaceChildren();const subtract=spec.operation==='-',current=spec.a+(subtract?-step:step),total=spec.a+(subtract?0:spec.b);
    modes.querySelectorAll('button').forEach((b,i)=>b.setAttribute('aria-pressed',String(['sticks','objects','numberline'][i]===mode)));
    controls.children[0].disabled=step===0;controls.children[1].disabled=step>=(mode==='geometry'?spec.count:spec.b);
    if(mode==='geometry'){
     const names={circle:'hình tròn',square:'hình vuông',triangle:'hình tam giác',rectangle:'hình chữ nhật'};
     description.textContent='Chạm “Thêm một bước” để đếm từng '+names[spec.shape]+'.';
     for(let i=0;i<spec.count;i++){const shape=node('span','','math-shape '+spec.shape+(i<step?' counted':''));shape.setAttribute('aria-hidden','true');picture.append(shape);}
     picture.setAttribute('aria-label',spec.count+' '+names[spec.shape]+', đã đếm '+step);equation.textContent='Đã đếm '+step+' '+names[spec.shape]+'.';return;
    }
    description.textContent='Bắt đầu với '+spec.a+' '+(spec.unit||'đơn vị')+'. Mỗi bước '+(subtract?'bớt':'thêm')+' 1, tất cả '+spec.b+' bước.';
    if(mode==='numberline'){
     const svg=document.createElementNS('http://www.w3.org/2000/svg','svg'),end=Math.max(spec.a,spec.a+(subtract?-spec.b:spec.b)),start=Math.max(0,Math.min(spec.a,spec.a+(subtract?-spec.b:spec.b))-2),span=Math.max(4,end-start+2),width=Math.max(300,span*36);
     svg.setAttribute('viewBox','0 0 '+width+' 115');svg.style.minWidth=width+'px';svg.setAttribute('aria-hidden','true');
     const add=(tag,attrs,text)=>{const n=document.createElementNS(svg.namespaceURI,tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;svg.append(n);};
     const x=v=>20+(v-start)*(width-40)/span;add('line',{x1:15,y1:68,x2:width-10,y2:68,stroke:'#203A32','stroke-width':3});
     for(let i=start;i<=start+span;i++){add('line',{x1:x(i),y1:62,x2:x(i),y2:75,stroke:'#203A32'});add('text',{x:x(i),y:98,'text-anchor':'middle','font-size':16,fill:'#203A32'},String(i));}
     for(let i=0;i<step;i++){const from=spec.a+(subtract?-i:i),to=from+(subtract?-1:1);add('path',{d:'M '+x(from)+' 62 Q '+((x(from)+x(to))/2)+' 5 '+x(to)+' 62',fill:'none',stroke:'#1F6248','stroke-width':3});}
     add('circle',{cx:x(current),cy:68,r:7,fill:'#1F6248'});picture.append(svg);
    }else{
     picture.className='math-picture math-'+mode;
     for(let i=0;i<total;i++){const removed=subtract&&i>=spec.a-step,added=!subtract&&i>=spec.a,visible=!added||i<spec.a+step;
      const item=node('span',mode==='sticks'?'':'●','math-item '+mode+(removed?' removed':'')+(added?' added':'')+(!visible?' waiting':''));item.setAttribute('aria-hidden','true');if(mode==='sticks'&&i%10===0)item.classList.add('ten-start');picture.append(item);}
    }
    picture.setAttribute('aria-label','Đang có '+current+' '+(spec.unit||'đơn vị')+', sau '+step+' bước.');
    equation.textContent=spec.a+' '+(subtract?'−':'+')+' '+step+' = '+current+(spec.unit?' ('+spec.unit+')':'');
   }render();
  }
 }
 const api={mount};global.VisualManipulatives=api;
})(typeof globalThis!=='undefined'?globalThis:this);
