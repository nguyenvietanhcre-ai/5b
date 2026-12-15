(function(global){'use strict';
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const answerPrefix=/^\s*(?:Đáp\s*số|Đáp\s*án|Kết\s*quả)\s*[:：]/iu;
function text(value){return answerPrefix.test(String(value??''))?`<strong class="solution-answer-inline">${escape(value)}</strong>`:escape(value);}
function answer(value,label='Đáp số'){return `<p class="solution-answer"><span>${escape(label)}: </span><strong>${escape(value)}</strong></p>`;}
function plain(value){if(Array.isArray(value))return value.map(plain).join('');if(typeof value==='string'||typeof value==='number')return String(value);if(!value||typeof value!=='object')return '';return value.type==='text'||value.type==='math'?String(value.text??value.latex??''):plain(value.children||[]);}
// Old lesson revisions remain immutable; omit their optional extension at presentation time.
const retryPrefix=/^\s*Thử\s+lại(?:\s*[:：/–—-]|\s*$)/iu;
const retryCore=/^\s*(?:(?:\d+[.)]\s*)?(?:Định hướng|Điểm mấu chốt|Bài giải)|Đáp\s*(?:số|án)|Kết\s*quả|Bước\s+\d+|Cách\s+\d+|Lưu\s*ý|Vì sao)/iu;
function withoutRetryText(value){
 const result=[];let skipping=false,changed=false;
 for(let line of String(value??'').replace(/\r\n?/g,'\n').split('\n')){
  if(retryPrefix.test(line)){skipping=true;changed=true;continue;}
  if(skipping){if(retryCore.test(line))skipping=false;else continue;}
  const trimmed=line.split(/(?<=[.!?;])\s+Thử\s+lại\s*[:：]/iu,1)[0];changed=changed||trimmed!==line;result.push(trimmed);
 }
 return changed?result.join('\n').trimEnd():String(value??'');
}
function withoutRetry(value){
 const nodes=Array.isArray(value)?value:[value],result=[];let heading=0;
 for(const node of nodes){
  const label=plain(node).trim(),tag=node?.tag||'',level=/^h[1-6]$/.test(tag)?Number(tag[1]):0;
  if(heading){if((level&&level<=heading)||retryCore.test(label))heading=0;else continue;}
  const container=Array.isArray(node?.children)&&!['p','li','strong','b','em','i','span','h1','h2','h3','h4','h5','h6'].includes(tag);
  if(retryPrefix.test(label)&&label.includes('\n')&&(typeof node==='string'||node?.type==='text')){const cleaned=withoutRetryText(typeof node==='string'?node:node.text);if(cleaned)result.push(typeof node==='string'?cleaned:{...node,text:cleaned});continue;}
  if(retryPrefix.test(label)&&!container){heading=level||(/^\s*Thử\s+lại\s*[:：]?\s*$/iu.test(label)?7:0);continue;}
  if(typeof node==='string'){const cleaned=withoutRetryText(node);if(cleaned)result.push(cleaned);}
  else if(node?.type==='text'){const cleaned=withoutRetryText(node.text);if(cleaned)result.push({...node,text:cleaned});}
  else if(Array.isArray(node?.children)){const children=withoutRetry(node.children);if(children.length||!node.children.length)result.push({...node,children});}
  else result.push(node);
 }
 return result;
}
function withoutExtension(value){
 const nodes=withoutRetry(value),result=[];
 const extension=/^(?:Em\s+thử\s+)?Vận\s+dụng(?:\s*[:：]|\s*$)/iu;
 const comparison=/^(?:(?:Xem\s+)?gợi\s+ý\s+)?Đối\s+chiếu(?:\s*[:：]|\s*$)/iu;
 const core=/^(?:Đáp\s*số|Đáp\s*án|Kết\s*quả|Thử\s*lại|Kiểm\s*tra|Bước\s+\d+)\s*[:：]/iu;
 let headingLevel=0,paired=false;
 for(const node of nodes){
  const label=plain(node).trim(),level=/^h[1-6]$/.test(node?.tag||'')?Number(node.tag[1]):0;
  if(headingLevel){if((level&&level<=headingLevel)||core.test(label))headingLevel=0;else continue;}
  if(extension.test(label)){headingLevel=level||(/^(?:Em\s+thử\s+)?Vận\s+dụng\s*[:：]?$/iu.test(label)?7:0);paired=true;continue;}
  if(paired&&comparison.test(label)){paired=false;continue;}
  paired=false;
  if(node&&typeof node==='object'&&Array.isArray(node.children)){
   const children=withoutExtension(node.children);
   if(children.length||!node.children.length)result.push({...node,children});
  }else result.push(node);
 }
 return result;
}
function blockClass(value){return answerPrefix.test(plain(value))?' class="solution-answer"':'';}
function decorate(root){if(!root?.querySelectorAll)return;for(const n of root.querySelectorAll('p,li'))if(!n.querySelector('p,li')&&answerPrefix.test(n.textContent))n.classList.add('solution-answer');}
function figure(src,alt,extra=''){return `<figure class="solution-diagram-figure"><img data-solution-diagram src="${escape(src)}" alt="${escape(alt)}" loading="lazy" decoding="async">${extra?`<figcaption>${extra}</figcaption>`:''}</figure>`;}
function sampleFigure(question){
 const image=question?.sampleDiagram;
 if(!image||typeof image.dataUrl!=='string'||!/^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/.test(image.dataUrl)||image.dataUrl.length>3000000)return '';
 const width=Number(image.width),height=Number(image.height);if(!(width>0&&height>0))return '';
 return `<figure class="solution-diagram-figure"><img data-solution-diagram${image.captionMode==='compact'?' data-compact-caption':''} src="${escape(image.dataUrl)}" alt="${escape(image.alt||'Hình trong đề bài')}" width="${width}" height="${height}" style="width:${width}px;max-width:100%;height:auto" decoding="async">${image.captionMode==='compact'&&image.caption?'<figcaption class="solution-diagram-summary">'+escape(image.caption)+'</figcaption>':''}</figure>`;
}
function captionRows(records){
 const usable=records.every(r=>Number.isFinite(r.x)&&Number.isFinite(r.y)&&!r.transformed);
 if(!usable)return {title:'Chú thích trong hình',rows:records.map(r=>r.text),grouped:false};
 const lines=[];for(const item of [...records].sort((a,b)=>a.y-b.y||a.x-b.x)){let row=lines.find(r=>Math.abs(r.y-item.y)<=Math.max(2,Math.min(5,(item.size||16)*.25)));if(!row){row={y:item.y,items:[]};lines.push(row);}row.items.push(item);}
 const isPair=row=>{const a=[...row.items].sort((a,b)=>a.x-b.x);return a.length===2&&a[0].bold&&!a[1].bold&&a.every(v=>!v.anchor||v.anchor==='start')&&a[1].x-a[0].x>30&&a[0].text.length<80;};
 if(lines.filter(isPair).length<2)return {title:'Chú thích trong hình',rows:records.map(r=>r.text),grouped:false};
 let title='Chú thích trong hình';const first=lines[0];if(first.items.length===1&&first.items[0].bold&&first.items[0].text.length>=10&&first.y<lines.find(isPair).y-10){title=first.items[0].text;lines.shift();}
 const rows=lines.flatMap(row=>{const items=[...row.items].sort((a,b)=>a.x-b.x);return isPair(row)?[items[0].text+': '+items[1].text]:items.map(x=>x.text);});return {title,rows,grouped:true};
}
function svgRecords(svg){return [...svg.querySelectorAll('text')].map(node=>{const inherited=name=>{let n=node;while(n&&n.nodeType===1){if(n.hasAttribute(name))return n.getAttribute(name);n=n.parentElement;}return null;};let n=node,transformed=false;while(n&&n.nodeType===1){if(n.hasAttribute('transform'))transformed=true;n=n.parentElement;}const weight=inherited('font-weight')||'';return {text:node.textContent.trim(),x:parseFloat(node.getAttribute('x')),y:parseFloat(node.getAttribute('y')),size:parseFloat(inherited('font-size'))||16,bold:weight==='bold'||Number(weight)>=600,anchor:inherited('text-anchor')||'start',transformed};}).filter(r=>r.text);}
const seen=typeof WeakSet!=='undefined'?new WeakSet():null;
const owner=()=>typeof PlatformAPI!=='undefined'?PlatformAPI.snapshot.account?.id:null;
async function labelsFor(image){if(image.hasAttribute('data-compact-caption'))return;if(!seen||seen.has(image))return;seen.add(image);const identity=owner();try{let xml='',src=image.getAttribute('src')||'';if(/^data:image\/svg\+xml;base64,/i.test(src)){const bytes=Uint8Array.from(atob(src.split(',')[1]),c=>c.charCodeAt(0));xml=new TextDecoder().decode(bytes);}else{const url=new URL(src,location.href);if(url.origin!==location.origin||!['http:','https:'].includes(url.protocol))return;const response=await fetch(url.href,{credentials:'same-origin',cache:'force-cache'});if(!response.ok||!response.headers.get('content-type')?.includes('image/svg+xml'))return;xml=await response.text();}if(xml.length>2000000||identity!==owner()||!image.isConnected)return;const svg=new DOMParser().parseFromString(xml,'image/svg+xml');if(svg.querySelector('parsererror')||svg.documentElement.localName!=='svg')return;const model=captionRows(svgRecords(svg));if(!model.rows.length)return;const figure=image.closest('figure');if(!figure||figure.querySelector('.solution-diagram-labels'))return;const caption=document.createElement('figcaption');caption.className='solution-diagram-labels';const title=document.createElement('strong');title.textContent=model.title;caption.dataset.groupedRows=String(model.grouped);const list=document.createElement('ul');for(const value of model.rows){const item=document.createElement('li');item.textContent=value;list.append(item);}caption.append(title,list);figure.append(caption);}catch{/* The original authorized image remains intact if optional captions cannot load. */}}
function enhance(root){if(root?.matches?.('img[data-solution-diagram]'))labelsFor(root);root?.querySelectorAll?.('img[data-solution-diagram]').forEach(labelsFor);}
if(typeof document!=='undefined'){const start=()=>{enhance(document);new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes)if(node.nodeType===1)enhance(node);}).observe(document.body,{childList:true,subtree:true});};if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();}
const api={escape,text,answer,plain,withoutRetryText,withoutRetry,withoutExtension,blockClass,decorate,figure,sampleFigure,enhance,captionRows};global.SolutionView=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
