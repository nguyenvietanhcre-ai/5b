(function(global){'use strict';
 const applyTaskPatch=(data,patch)=>{
  if(!patch?.task)return patch;
  const tasks=data.tasks.map(t=>t.id===patch.task.id?{...t,state:patch.task.state}:t),bySkill=new Map(data.skills.map(s=>[s.id,s])),targets=[];
  for(const skillId of new Set(tasks.map(t=>t.skillId))){
   const steps=tasks.filter(t=>t.skillId===skillId&&!t.needsContent),pending=steps.filter(t=>t.state!=='done'),skill=bySkill.get(skillId);
   if(!pending.length||!skill)continue;
   targets.push({skillId,title:skill.title,steps,current:pending[0],done:steps.filter(t=>t.state==='done').length,total:steps.length,score:skill.score,independentCount:skill.independentCount});
  }
  targets.sort((a,b)=>(a.score===null)-(b.score===null)||(a.score??101)-(b.score??101)||(a.title<b.title?-1:a.title>b.title?1:0));
  return {...data,tasks,revision:patch.revision,focusedPlan:{focus:targets[0]||null,targets,remaining:targets.length}};
 };
 global.JourneyTaskPatch=applyTaskPatch;
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);if(cls)n.className=cls;return n;};
 const btn=(label,fn,secondary=false)=>{const b=global.UIControls?global.UIControls.create(document,label,{className:secondary?'outline secondary':'dark'}):node('button',label,'btn '+(secondary?'outline secondary':'dark'));b.classList.add('journey-control');b.type='button';b.onclick=async()=>{if(b.disabled)return;b.disabled=true;try{await fn();}catch(e){const p=b.closest('.journey-parent,.journey-card,main')?.querySelector('[data-error]');if(p){p.textContent=e.message;p.classList.add('error');}else alert(e.message);}finally{b.disabled=false;}};return b;};
 const link=(label,href)=>{const a=node('a',label,'btn outline journey-control');a.href=typeof href==='string'&&/^\/(?!\/)/.test(href)&&!/[\\\s]/.test(href)?href:'/tai-khoan/';return a;};
 const date=v=>v?new Date(v).toLocaleString('vi-VN'):'Chưa xác định';
 const status=()=>{const p=node('p','','journey-status');p.dataset.error='';p.setAttribute('role','status');return p;};
 const card=(title)=>{const s=node('section',undefined,'journey-card');if(title)s.append(node('h2',title));return s;};
 const empty=(host,message)=>host.append(node('p',message,'journey-empty'));
 const chips=(host,values)=>{for(const v of values)host.append(node('span',v,'journey-chip'));};
 const input=(form,label,type='text',value='')=>{const wrap=node('label',label),n=node(type==='textarea'?'textarea':type==='select'?'select':'input');if(!['textarea','select'].includes(type))n.type=type;if(value!==undefined)n.value=value;wrap.append(n);form.append(wrap);return n;};
 const option=(select,label,value)=>{const o=node('option',label);o.value=value;select.append(o);return o;};
 const prompt=(host,blocks)=>{for(const b of Array.isArray(blocks)?blocks:[{text:String(blocks||'')}]){if(typeof b==='string')host.append(node('p',b));else if(b?.text)host.append(node('p',b.text));}};
 const table=(host,heads,rows)=>{const wrap=node('div',undefined,'journey-table-wrap'),t=node('table'),head=node('thead'),tr=node('tr');for(const h of heads){const th=node('th',h);th.scope='col';tr.append(th);}head.append(tr);t.append(head);const body=node('tbody');for(const cells of rows){const r=node('tr');for(const c of cells){const td=node('td');if(c instanceof Node)td.append(c);else td.textContent=String(c??'—');r.append(td);}body.append(r);}t.append(body);wrap.append(t);host.append(wrap);return body;};

 const scoreText=v=>Number(v).toLocaleString('vi-VN',{maximumFractionDigits:2});
 const shortDate=v=>new Date(v).toLocaleDateString('vi-VN');
 function svgNode(tag,attrs={},value){const n=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,String(v));if(value!==undefined)n.textContent=value;return n;}
 function skillDonut(data){const svg=svgNode('svg',{viewBox:'0 0 100 100',class:'j-skill-donut',role:'img','aria-label':data.mastered+' kỹ năng vững, '+data.review+' cần ôn, '+data.unknown+' chưa đủ dữ liệu'}),circumference=2*Math.PI*37;svg.append(svgNode('circle',{cx:50,cy:50,r:37,fill:'none',stroke:'#e2e6dc','stroke-width':11}));let offset=0;for(const [key,color]of [['mastered','var(--green)'],['review','var(--orange)']]){const length=circumference*data[key]/data.total;if(length)svg.append(svgNode('circle',{cx:50,cy:50,r:37,fill:'none',stroke:color,'stroke-width':11,'stroke-dasharray':length+' '+(circumference-length),'stroke-dashoffset':-offset,transform:'rotate(-90 50 50)'}));offset+=length;}svg.append(svgNode('text',{x:50,y:48,'text-anchor':'middle',class:'j-donut-total'},data.total),svgNode('text',{x:50,y:64,'text-anchor':'middle',class:'j-donut-label'},'kỹ năng'));return svg;}
 function scoreLine(points){const svg=svgNode('svg',{viewBox:'0 0 300 80',class:'j-score-line',role:'img','aria-label':'Điểm lần đầu: '+points.map(p=>scoreText(p.score)).join(' → ')}),xy=points.map((p,i)=>[14+i*272/(points.length-1),65-p.score*5]);svg.append(svgNode('line',{x1:14,x2:286,y1:65,y2:65,stroke:'#dce3d6'}),svgNode('polyline',{points:xy.map(p=>p.join(',')).join(' '),fill:'none',stroke:'var(--green)','stroke-width':2.5}));for(const [x,y]of xy)svg.append(svgNode('circle',{cx:x,cy:y,r:4,fill:'var(--green)',stroke:'var(--paper)','stroke-width':2}));return svg;}
 const parents=new Set();
 const proofDialogs=new Set();
 function validParent(context){const p=global.FamilyProfiles;return p?.state.scope==='parent_full'&&p.state.context===context&&p.profileOf().type==='parent';}
 function mountParent(host,child,context){
  if(!host||host.querySelector('.journey-parent'))return;
  const panel=node('details',undefined,'journey-parent journey'),summary=node('summary','Hồ sơ học tập của '+(child.nickname||child.name||'con'));
  panel.append(summary);host.append(panel);parents.add(panel);
  if(!['VIP','VIP+','SVip'].includes(child.membership)){
   panel.append(node('p','Bản đồ kỹ năng, Kế hoạch ôn và Sổ tiến bộ dành cho gói VIP trở lên ở mọi khối lớp. Chọn gói học cho con để mở cả ba mục.','journey-empty'));return;
  }
  const tabs=node('div',undefined,'journey-tabs'),body=node('div'),message=status();panel.append(summary,tabs,message,body);
  let data=null,active='skills',loading=false,selectedGroup=null,selectedSkill=null,focusSkill=null,progressShown=3;
  const req=(body)=>global.FamilyProfiles.request('children/learning-journey'+(body?'':'?childId='+child.id),body,{expectedContext:context});
  async function proof(key){
   const endpoint='children/learning-journey?childId='+child.id+'&evidence='+encodeURIComponent(key),value=await global.FamilyProfiles.request(endpoint,undefined,{expectedContext:context});if(!validParent(context))return;
   const dialog=node('dialog',undefined,'journey'),urls=[];dialog.style.maxWidth='min(900px,95vw)';dialog.style.maxHeight='90vh';dialog.append(node('h2',value.title));proofDialogs.add(dialog);
   const close=btn('Đóng bài làm',()=>dialog.close(),true);dialog.append(close,status());
   async function resource(kind,id,image=false){
    if(!validParent(context))throw Error('Hồ sơ vừa thay đổi.');const response=await fetch('/api/family/'+endpoint+'&resource='+encodeURIComponent(kind+':'+id),{credentials:'same-origin',cache:'no-store',headers:{'X-Family-Context':context}});
    if(!response.ok)throw Error((await response.json()).error||'Chưa mở được tệp.');const blob=await response.blob();if(!validParent(context))return;const url=URL.createObjectURL(blob);urls.push(url);
    if(image){const img=node('img');img.src=url;img.alt='Trang nguồn '+(Number(id)+1);img.className='source-page';dialog.append(img);}else{const a=node('a','Tải tệp','btn outline');a.href=url;a.download='bai-lam'+(blob.type==='application/pdf'?'.pdf':'.png');dialog.append(a);a.click();}
   }
   for(const q of value.questions){const row=card(q.label);prompt(row,q.prompt);row.append(node('h3','Bài làm của con'),node('pre',q.answer||'Chưa có bài gõ'));if(q.expected!==null&&q.expected!==undefined)row.append(node('p','Đáp số: '+q.expected));if(q.mark){row.append(node('p','Điểm: '+q.mark.score),node('p',q.mark.comment||''));chips(row,q.mark.errors||[]);}else if(q.correct!==undefined)row.append(node('p',q.correct===true?'Đúng đáp số':q.correct===false?'Chưa đúng đáp số':'Chờ chấm tự luận'));prompt(row,q.solution);for(const f of q.files||[])row.append(btn('Xem / tải '+f.filename,()=>resource('files',f.id),true));dialog.append(row);}
   for(let i=0;i<value.pages;i++)dialog.append(btn('Xem trang nguồn '+(i+1),()=>resource('pages',i,true),true));
   dialog.addEventListener('close',()=>{urls.forEach(URL.revokeObjectURL);proofDialogs.delete(dialog);dialog.remove();},{once:true});document.body.append(dialog);dialog.showModal();close.focus();
  }
  for(const [key,label]of [['skills','Bản đồ kỹ năng'],['tasks','Kế hoạch ôn'],['history','Sổ tiến bộ']]){const b=btn(label,()=>{active=key;render();},true);b.dataset.tab=key;tabs.append(b);}
  let retryTimer=null,retries=0;
  const retry=btn('Thử tải lại',()=>{retries=0;return load();},true);retry.hidden=true;panel.append(retry);
  function schedule(){
   if(retryTimer||retries>=3||!panel.open||!panel.isConnected||!validParent(context)){retry.hidden=false;return;}
   const delay=[2000,5000,10000][retries++];retryTimer=setTimeout(()=>{retryTimer=null;if(panel.open&&panel.isConnected&&validParent(context))load();},delay);
  }
  async function load(){
   if(loading||!validParent(context)||!panel.open)return;
   loading=true;retry.hidden=true;message.classList.remove('error');message.textContent=data?'Đang cập nhật hồ sơ…':'Đang tải hồ sơ…';
   try{const value=await req();if(!validParent(context)||!panel.isConnected)return;data=value;message.textContent=value.updating?'Đang cập nhật bài mới. Ba mẹ đang xem bản hoàn chỉnh gần nhất.':'';render();if(value.updating)schedule();else retries=0;}
   catch(e){if(!validParent(context)||!panel.isConnected)return;message.textContent=e.message;if(e.code==='learning_journey_building')schedule();else{message.classList.add('error');retry.hidden=false;}}
   finally{loading=false;}
  }
  panel.addEventListener('toggle',()=>{if(!panel.open){clearTimeout(retryTimer);retryTimer=null;return;}if(!data)load();else if(data.updating)schedule();});
  function render(){
   if(!validParent(context)){body.replaceChildren();data=null;return;}if(!data)return;body.replaceChildren();
   for(const b of tabs.children)b.setAttribute('aria-pressed',String(b.dataset.tab===active));
   if(active==='skills')renderSkills();else if(active==='tasks')renderPlan();else renderProgress();
  }
  function renderSkills(){
   const chart=data.skillChart;if(!chart?.total)return empty(body,'Chưa có nhóm kỹ năng được thiết lập cho con. Bản đồ sẽ hiển thị khi có dữ liệu kỹ năng phù hợp.');
   const overview=node('div',undefined,'j-chart-overview'),summary=node('div',undefined,'j-chart-summary');overview.append(skillDonut(chart));
   summary.append(node('h3','Bức tranh kỹ năng'),node('p','Chạm một mạch để xem chi tiết.','j-subtitle'));
   const legend=node('div',undefined,'j-chart-legend');for(const [cls,label,count]of [['strong','Đã vững',chart.mastered],['review','Cần ôn',chart.review],['unknown','Chưa đủ dữ liệu',chart.unknown]]){const item=node('span',label+' '+count,'j-legend-item '+cls);legend.append(item);}summary.append(legend);overview.append(summary);body.append(overview);
   const bars=node('div',undefined,'j-skill-bars');
   for(const group of chart.groups){const row=btn('',()=>{selectedGroup=selectedGroup===group.id?null:group.id;selectedSkill=null;render();},true);row.classList.add('j-skill-row');row.setAttribute('aria-expanded',String(selectedGroup===group.id));row.setAttribute('aria-controls','journey-group-'+child.id);row.setAttribute('aria-label',group.title+': '+group.mastered+' vững, '+group.review+' cần ôn, '+group.unknown+' chưa đủ dữ liệu');
    const labels=node('span',undefined,'j-skill-labels');labels.append(node('strong',group.title),node('small',group.mastered||group.review?group.mastered+' vững · '+group.review+' cần ôn':'Chưa đủ dữ liệu'));
    const bar=node('span',undefined,'j-stacked-bar');bar.setAttribute('aria-hidden','true');for(const [key,cls]of [['mastered','strong'],['review','review'],['unknown','unknown']]){if(group[key]){const segment=node('span',undefined,cls);segment.style.width=(100*group[key]/group.total)+'%';bar.append(segment);}}
    row.append(labels,bar,node('span',selectedGroup===group.id?'−':'+','j-chart-cue'));bars.append(row);
   }body.append(bars);
   const group=chart.groups.find(g=>g.id===selectedGroup);
   if(group){const detail=node('section',undefined,'j-chart-detail');detail.id='journey-group-'+child.id;detail.append(node('h4',group.title));const choose=node('div',undefined,'j-skill-choices');
    for(const s of data.skills.filter(s=>group.skillIds.includes(s.id))){const b=btn(s.title,()=>{selectedSkill=s.id;render();},true);b.classList.add('j-skill-chip');b.dataset.level=s.status==='Đã vững'?'strong':s.status==='Cần ôn'?'review':'unknown';b.setAttribute('aria-pressed',String(selectedSkill===s.id));choose.append(b);}detail.append(choose);
    const skill=data.skills.find(s=>s.id===selectedSkill);
    if(skill){const proofBox=node('div',undefined,'j-skill-proof');proofBox.append(node('strong',skill.status),node('p',skill.independentCount+' câu độc lập · cần ít nhất '+skill.minEvidence+' câu, đạt '+skill.threshold+'%.','j-subtitle'));
     if(!skill.evidence.length)empty(proofBox,'Chưa có bài làm bằng chứng.');
     for(const e of skill.evidence.slice(0,3))proofBox.append(btn(date(e.finished_at)+' · '+e.earned+'/'+e.maximum+' điểm · '+(e.first_attempt?'lần đầu':'đã gặp câu'),()=>proof(e.attempt_key),true));detail.append(proofBox);
    }body.append(detail);
   }
   const about=node('details',undefined,'j-explanation');about.append(node('summary','Cách đọc biểu đồ'),node('p','Mỗi đoạn màu biểu thị số kỹ năng, không phải điểm 0–100. Phần xám là chưa đủ bằng chứng. '+data.notice));body.append(about);
  }
  function renderPlan(){
   const plan=data.focusedPlan,targets=plan?.targets||[];
   if(!targets.length){const done=node('section',undefined,'j-focus-card');done.append(node('span','✓','j-focus-icon'),node('h3','Chưa có việc ôn cần làm'),node('p','Kế hoạch sẽ cập nhật khi con có bài làm mới hoặc lỗi cần chữa.'));body.append(done);return;}
   let focus=targets.find(t=>t.skillId===focusSkill)||plan.focus;focusSkill=focus.skillId;
   const task=focus.current,position=focus.steps.findIndex(t=>t.id===task.id),box=node('section',undefined,'j-focus-card');
   box.append(node('p','MỤC TIÊU ĐANG ÔN','j-eyebrow'),node('h3',focus.title),node('p',task.reason,'j-subtitle'));
   const steps=node('div',undefined,'j-focus-steps');for(const [i,step]of focus.steps.entries()){const span=node('span',String(i+1)+' '+(step.id.endsWith(':learn')?'Ôn nền':step.id.endsWith(':practice')?'Chữa bài':'Kiểm lại'),step.state==='done'?'done':i===position?'current':'');if(i===position)span.setAttribute('aria-current','step');steps.append(span);}box.append(steps);
   box.append(node('p','Bước '+(position+1)+' / '+focus.total,'j-eyebrow'),node('h4',task.id.endsWith(':learn')?'Ôn lại điểm mấu chốt':task.id.endsWith(':practice')?'Chữa bài còn mất điểm':'Làm một bài mới cùng chuyên đề'));
   const actions=node('div',undefined,'journey-actions');
   if(task.id.endsWith(':practice'))actions.append(btn('Xem bài cần chữa',()=>proof(task.attemptKey)));
   else if(task.id.endsWith(':learn')&&task.href)actions.append(link('Mở bài học nền',task.href));
   else if(task.followupReference){actions.append(link('Luyện cùng dạng','/thi-thu/?followup='+encodeURIComponent(JSON.stringify(task.followupReference))));box.append(node('p','Mở bằng hồ sơ học sinh để chọn số câu và xác nhận ví.','j-subtitle'));}
   else box.append(node('p','Con vào Luyện tập trong hồ sơ học sinh, chọn đúng chuyên đề này. Điểm lần đầu của bài mới sẽ được ghi vào Sổ tiến bộ.','j-subtitle'));
   const complete=btn('Đã hoàn thành bước này',async()=>{message.textContent='Đang lưu…';const result=await req({childId:child.id,taskId:task.id,state:'done',revision:data.revision,patch:true});if(!validParent(context))return;data=applyTaskPatch(data,result);message.textContent='Đã lưu. Chuyển sang việc tiếp theo.';render();},true);actions.append(complete);box.append(actions);body.append(box);
   if(targets.length>1){const choose=node('details',undefined,'j-focus-switch');choose.append(node('summary','Đổi mục tiêu · '+targets.length+' chuyên đề cần ôn'));const select=input(choose,'Chọn một mục tiêu','select');for(const t of targets)option(select,t.title,t.skillId);select.value=focusSkill;select.onchange=()=>{focusSkill=select.value;render();};body.append(choose);}
  }
  function renderProgress(){
   const groups=data.progressGroups||[];
   body.append(node('h3','Điểm ở lần làm đầu'),node('p','So sánh các bài cùng dạng đề và chuyên đề. Điểm làm lại không thay thế điểm lần đầu.','j-subtitle'));
   if(!groups.length)return empty(body,'Chưa có bài đã nộp để ghi điểm lần đầu.');
   for(const group of groups.slice(0,progressShown)){
    const box=node('section',undefined,'j-progress-card');box.append(node('p',group.kindTitle+' · Lớp '+group.grade,'j-eyebrow'),node('h4',group.topicTitle));
    if(!group.latest){box.append(node('p','Đang chờ chấm / công bố kết quả.','j-subtitle'));body.append(box);continue;}
    const score=node('div',undefined,'j-score-compare');
    const scorePart=(label,item)=>{const wrap=node('div');wrap.append(node('small',label),node('strong',scoreText(item.score)+'/10'),node('time',shortDate(item.finishedAt)));return wrap;};
    score.append(scorePart(group.firstAttemptCount>1?'Bài cũ · lần đầu':'Bài đầu tiên',group.baseline));
    if(group.delta!==null){score.append(node('span','→','j-score-arrow'),scorePart('Bài mới · lần đầu',group.latest));const delta=node('span',(group.delta>0?'+':'')+scoreText(group.delta)+' điểm','j-delta'+(group.reliable?' confirmed':''));score.append(delta);}box.append(score);
    const scored=group.points.filter(p=>p.score!==null);if(scored.length>1)box.append(scoreLine(scored));
    box.append(node('p',group.delta===null?group.note:group.reliable?group.assessment+' · '+group.note:'Tham khảo: '+group.note,'j-progress-note'));
    const details=node('details');details.append(node('summary','Xem '+group.firstAttemptCount+' lần đầu'+(group.retakeCount?' · '+group.retakeCount+' lượt làm lại đã tách riêng':'')));
    for(const p of group.points)details.append(btn(shortDate(p.finishedAt)+' · '+(p.score===null?'Chờ điểm':scoreText(p.score)+'/10')+' · '+p.title,()=>proof(p.id),true));box.append(details);body.append(box);
   }
   if(groups.length>progressShown)body.append(btn('Xem thêm nhóm bài',()=>{progressShown+=3;render();},true));
  }
 }

 function assistLabel(v){return ({none:'Tự làm',visual:'Có đồ dùng trực quan',hint:'Có gợi ý',unknown:'Chưa rõ mức trợ giúp'})[v]||v;}
 function clearParents(){for(const d of proofDialogs)d.close();for(const p of parents){p.replaceChildren(node('summary','Hồ sơ đã thay đổi — mở lại Góc Phụ Huynh'));p.open=false;}parents.clear();}
 for(const event of ['family-access-invalidated','family-profile-changed','family-privilege-expired','family-guest'])addEventListener(event,clearParents);

 let timer,saveTimer,attempt,index=0,dirty=false,queue=Promise.resolve(),pageEpoch=0;
 const content=()=>document.querySelector('#journey-content');
 const api=(path='',body)=>PlatformAPI.request('learning-journey'+path,body);
 function resetTimer(){clearInterval(timer);timer=null;clearTimeout(saveTimer);}
 async function studentHome(){
  resetTimer();const epoch=++pageEpoch,host=content();host.replaceChildren(node('p','Đang tải các đợt kiểm tra…'));
  const data=await api();if(epoch!==pageEpoch)return;host.replaceChildren();const message=status();host.append(message);
  if(!data.events.length)return empty(host,'Chưa có đợt kiểm tra tháng hoặc thi có chấm đang mở cho khối '+data.grade+'. Thầy cô sẽ công bố khi đề và lịch đã sẵn sàng.');
  for(const e of data.events){const s=card(e.title),actions=node('div',undefined,'journey-actions');chips(s,[{curriculum:'Theo chương trình',clc:'Kiểm tra CLC',graded:'Thi có giáo viên chấm'}[e.kind],e.month,e.duration_minutes+' phút']);s.append(node('p',e.scope),node('p','Mở: '+date(e.opens_at)+' · Đóng: '+date(e.closes_at),'journey-meta'),node('p','Công bố: '+date(e.results_at),'journey-meta'),status());
   if(e.attempt)actions.append(btn(e.attempt.submittedAt?'Xem bài làm':'Tiếp tục',()=>openAttempt(e.attempt.id)));
   else{const b=btn('Bắt đầu kiểm tra',async()=>{await acknowledgeNotice('event',e.id);const value=await api('/events/'+e.id+'/start',{requestKey:crypto.randomUUID()});location.hash='attempt='+value.attempt.id;});b.disabled=e.status!=='published'||data.serverNow<e.opens_at||data.serverNow>=e.closes_at;actions.append(b);}
   actions.append(btn('Bảng xếp hạng',()=>showRanking(e.id),true));
   if(e.attempt?.released)actions.append(btn('Ôn lại đề này',async()=>{const value=await api('/events/'+e.id+'/start',{requestKey:crypto.randomUUID(),retryOf:e.attempt.id});location.hash='attempt='+value.attempt.id;},true));
   s.id='journey-event-'+e.id;s.append(actions);if(e.attempt&&!e.attempt.first)s.append(node('p','Lượt ôn không tham gia xếp hạng.'));host.append(s);
  }
 }
 async function showRanking(id){resetTimer();const value=await api('/events/'+id+'/leaderboard'),host=content();host.replaceChildren(btn('← Các đợt kiểm tra',()=>{location.hash='';studentHome();},true),node('h2','Bảng xếp hạng'),node('p',value.notice),status());
  if(!value.rows.length)return empty(host,'Chưa có kết quả đủ điều kiện xếp hạng.');
  const rows=table(host,['Hạng','Tên hiển thị','Điểm / 10','Thời gian'],value.rows.map(r=>[r.rank,r.name+(r.mine?' (em)':''),r.score,Math.floor(r.duration/60)+' phút '+r.duration%60+' giây']));value.rows.forEach((r,i)=>{if(r.mine)rows.children[i].classList.add('mine');});
  if(value.mine&&!value.rows.some(r=>r.mine))host.append(node('p','Hạng của em: '+value.mine.rank));
 }
 async function openAttempt(id){resetTimer();const epoch=++pageEpoch;const result=await api('/attempts/'+id);if(epoch!==pageEpoch)return;attempt=result.attempt;if(attempt.released)await acknowledgeNotice('result',attempt.id);index=Math.min(index,attempt.questions.length-1);dirty=false;renderAttempt();}
 function saveDraft(){
  clearTimeout(saveTimer);if(!attempt||attempt.submittedAt||!dirty)return queue;
  const current=attempt,answers=structuredClone(current.answers),signature=JSON.stringify(answers);
  queue=queue.catch(()=>{}).then(async()=>{if(attempt!==current)return;const result=await api('/attempts/'+current.id+'/save',{revision:current.revision,answers});if(attempt!==current)return;current.revision=result.attempt.revision;dirty=JSON.stringify(current.answers)!==signature;document.querySelector('#journey-save-state').textContent=dirty?'Đang lưu thay đổi…':'Đã lưu';});
  queue.catch(e=>{const s=document.querySelector('#journey-save-state');if(s){s.textContent='Chưa lưu: '+e.message;s.classList.add('error');}});return queue;
 }
 function changeAnswer(value){attempt.answers[String(index)]=value;dirty=true;document.querySelector('#journey-save-state').textContent='Đang lưu…';clearTimeout(saveTimer);saveTimer=setTimeout(saveDraft,10000);}
 function renderAttempt(){
  resetTimer();const host=content(),a=attempt,q=a.questions[index];host.replaceChildren();const back=btn('← Danh sách kiểm tra',async()=>{await saveDraft();location.hash='';await studentHome();},true);host.append(back,node('h2',a.title),node('p',a.first?'Lần làm đầu — không mở gợi ý hoặc đồ dùng hỗ trợ.':'Ôn lại — không tham gia bảng xếp hạng.','journey-meta'));
  const msg=status();host.append(msg);
  if(a.submittedAt){host.append(node('p',a.status+(a.released?' · '+a.earned+'/'+a.maximum+' điểm':' · Công bố dự kiến '+date(a.resultsAt)),'journey-score'));if(a.correction){const c=card('Buổi chữa chung');c.append(node('p',date(a.correction.starts_at)+' → '+date(a.correction.ends_at)),node('p',a.correction.notes));const l=node('a','Mở buổi chữa','btn dark');l.href=a.correction.location;l.rel='noopener';c.append(l);host.append(c);}}
  else{const bar=node('div',undefined,'journey-timer'),clock=node('strong'),saved=node('span','Đã tải bài đã lưu');saved.id='journey-save-state';bar.append(clock,saved);host.append(bar);const deadline=new Date(a.dueAt).getTime(),server=new Date(a.serverNow).getTime(),offset=server-Date.now();let checking=false;const tick=()=>{const left=Math.max(0,Math.ceil((deadline-Date.now()-offset)/1000));clock.textContent='Còn '+Math.floor(left/60)+':'+String(left%60).padStart(2,'0');if(!left&&!checking){checking=true;clearInterval(timer);openAttempt(a.id).catch(e=>{msg.textContent=e.message;});}};tick();timer=setInterval(tick,1000);}
  const nav=node('div',undefined,'journey-question-grid');for(let i=0;i<a.questions.length;i++){const b=btn(String(i+1),async()=>{await saveDraft();index=i;renderAttempt();},i!==index);b.setAttribute('aria-label','Câu '+(i+1)+(a.answers[String(i)]?' · Đã trả lời':' · Chưa trả lời'));if(i===index)b.setAttribute('aria-current','step');nav.append(b);}host.append(nav);
  const sheet=card(q.label);prompt(sheet,q.prompt);sheet.append(node('p','Thang điểm: '+q.rubric.map(r=>r.label+' ('+r.maxPoints+')').join('; '),'journey-meta'));
  if(a.pages){const details=node('details'),sum=node('summary','Xem trang đề gốc và hình vẽ');details.append(sum);details.ontoggle=()=>{if(details.open&&!details.querySelector('img'))for(let i=0;i<a.pages;i++){const image=node('img');image.className='source-page';image.src='/api/v1/learning-journey/attempts/'+a.id+'/pages/'+i;image.alt='Trang đề nguồn '+(i+1);image.loading='lazy';details.append(image);}};sheet.append(details);}
  if(q.mode==='choice')for(const [i,value]of q.options.entries()){const label=node('label',undefined,'journey-choice'),radio=node('input');radio.type='radio';radio.name='journey-answer';radio.value=value;radio.checked=a.answers[String(index)]===String(value);radio.disabled=!!a.submittedAt;radio.onchange=()=>changeAnswer(String(value));label.append(radio,node('span',String.fromCharCode(65+i)+'. '+value));sheet.append(label);}
  else{const field=input(sheet,q.mode==='essay'?'Trình bày bài làm':'Đáp số',q.mode==='essay'?'textarea':'text',a.answers[String(index)]||'');field.maxLength=20000;field.disabled=!!a.submittedAt;field.oninput=()=>changeAnswer(field.value);}
  if(q.visual&&!a.submittedAt){const v=node('div');sheet.append(v);global.VisualManipulatives.mount(v,q.visual,async()=>{await saveDraft();const r=await api('/attempts/'+a.id+'/visual',{revision:a.revision,position:index});a.revision=r.attempt.revision;a.assistance=true;});}
  if(!a.submittedAt&&q.mode==='essay'){const file=input(sheet,'Ảnh hoặc PDF bài làm (tối đa 2 MB/tệp)','file');file.accept='image/jpeg,image/png,image/webp,application/pdf';sheet.append(btn('Gửi tệp cho câu này',async()=>{await saveDraft();const f=file.files[0];if(!f)throw Error('Chọn ảnh hoặc PDF trước.');if(f.size>2*1024*1024)throw Error('Tệp tối đa 2 MB.');const data=await fileData(f),r=await api('/attempts/'+a.id+'/files',{revision:a.revision,position:index,filename:f.name,mime:f.type,data});attempt=r.attempt;renderAttempt();},true));}
  for(const f of q.files){const l=node('a',f.filename,'btn outline');l.href='/api/v1/learning-journey/attempts/'+a.id+'/files/'+f.id;l.target='_blank';l.rel='noopener';sheet.append(l);}
  if(a.released){const m=a.marks[index];sheet.append(node('h3','Nhận xét'),node('p',m.score+'/'+q.rubric.reduce((s,r)=>s+r.maxPoints,0)+' điểm'),node('p',m.comment||'Đã chấm theo thang điểm.'));chips(sheet,m.errors||[]);if(q.answer!==undefined&&q.answer!==null)sheet.append(node('p','Đáp số: '+q.answer));prompt(sheet,q.solution);}
  host.append(sheet);const actions=node('div',undefined,'journey-actions');if(index>0)actions.append(btn('Câu trước',async()=>{await saveDraft();index--;renderAttempt();},true));if(index<a.questions.length-1)actions.append(btn('Câu sau',async()=>{await saveDraft();index++;renderAttempt();}));
  if(!a.submittedAt){actions.append(btn('Lưu bài',saveDraft,true));const submit=btn('Nộp bài',()=>{const missing=a.questions.filter((q,i)=>!String(a.answers[String(i)]||'').trim()&&!q.files.length).length;const confirm=card('Xác nhận nộp bài');confirm.append(node('p',missing?'Còn '+missing+' câu chưa có bài làm. Nộp rồi sẽ khóa bài.':'Nộp rồi sẽ khóa bài và các tệp đã gửi.'),status(),btn('Xác nhận nộp',async()=>{await saveDraft();const r=await api('/attempts/'+a.id+'/submit',{revision:a.revision,answers:a.answers});attempt=r.attempt;dirty=false;renderAttempt();}),btn('Tiếp tục làm',()=>confirm.remove(),true));submit.disabled=true;host.append(confirm);confirm.scrollIntoView({behavior:'smooth',block:'center'});});actions.append(submit);}
  else if(a.released&&a.first)actions.append(btn('Ôn lại đề này',async()=>{const r=await api('/events/'+a.eventId+'/start',{requestKey:crypto.randomUUID(),retryOf:a.id});index=0;location.hash='attempt='+r.attempt.id;}));host.append(actions);
 }
 function fileData(file){return new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result).split(',')[1]);r.onerror=()=>reject(Error('Không đọc được tệp.'));r.readAsDataURL(file);});}
 addEventListener('beforeunload',e=>{if(dirty){saveDraft();e.preventDefault();e.returnValue='';}});

 let staffCsrf='',staffData,staffEditors={};
 async function staffRequest(path='',body){const response=await (global.SharedRequests?.fetch||fetch)('/api/staff/learning-journey'+path,{method:body===undefined?'GET':'POST',credentials:'same-origin',cache:'no-store',requestIdentity:'journey:'+staffCsrf,headers:body===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':staffCsrf},body:body===undefined?undefined:JSON.stringify(body)});const value=await response.json();if(!response.ok)throw Error(value.error||'Chưa thực hiện được.');return value;}
 async function staffHome(){
  const host=content();staffEditors={};staffData=await staffRequest('/list');host.replaceChildren();const actions=node('div',undefined,'journey-actions');
  if(staffData.admin){actions.append(btn('Thêm kỹ năng',skillForm),btn('Gắn kỹ năng / đồ dùng vào câu',tagForm,true),btn('Tạo đợt kiểm tra',()=>eventForm()));}host.append(actions,status());
  if(!staffData.events.length)empty(host,'Chưa có đợt đánh giá. Quản trị tạo nháp, gắn nguồn/kỹ năng/thang điểm, duyệt rồi công bố.');
  for(const e of staffData.events){const s=card(e.title);chips(s,['Khối '+e.grade,e.month,e.status]);s.append(node('p','Mở '+date(e.opens_at)+' · Đóng '+date(e.closes_at)),btn('Quản lý và chấm bài',()=>eventDetail(e.id)));host.append(s);}
 }
 function formShell(title){const host=content(),s=card(title);host.replaceChildren(btn('← Danh sách',staffHome,true),s);const error=status();s.append(error);return s;}
 function skillsSelect(host,label,grade,selected=[]){const sel=input(host,label,'select');sel.multiple=true;sel.size=5;for(const s of staffData.skills.filter(s=>!grade||s.grade===Number(grade)))option(sel,'Lớp '+s.grade+' · '+s.title,s.id).selected=selected.includes(s.id);return sel;}
 const selected=s=>[...s.selectedOptions].map(o=>o.value);
 async function editorMetadata(mode){const data=staffEditors[mode]||(staffEditors[mode]=await staffRequest('/editor-data/'+mode));Object.assign(staffData,{skills:data.skills},data.staff?{staff:data.staff}:{});return data;}
 async function skillForm(){await editorMetadata('skills');const s=formShell('Kỹ năng học tập'),id=input(s,'Mã kỹ năng (chữ thường, số, dấu -)'),title=input(s,'Tên kỹ năng'),grade=input(s,'Khối','select');for(let i=1;i<=5;i++)option(grade,'Lớp '+i,i);const pre=skillsSelect(s,'Kỹ năng tiên quyết',null),href=input(s,'Đường dẫn bài học nền trong website'),minimum=input(s,'Số câu độc lập tối thiểu','number','3'),threshold=input(s,'Tỉ lệ điểm để đánh dấu vững (%)','number','80');s.append(node('p','Các ngưỡng do giáo viên quyết định; bài cũ chưa rõ trợ giúp không tự tính là bằng chứng độc lập.','journey-meta'),btn('Lưu kỹ năng',async()=>{await staffRequest('/skills',{id:id.value,title:title.value,grade:Number(grade.value),prerequisites:selected(pre),lessonHref:href.value,minEvidence:Number(minimum.value),threshold:Number(threshold.value)});await staffHome();}));}
 async function tagForm(){
  const data=await editorMetadata('tag'),s=formShell('Gắn kỹ năng và đồ dùng cho câu đã có'),source=input(s,'Nguồn câu hỏi','select');for(const q of data.versions)option(source,'Lớp '+q.grade+' · '+q.title,'version:'+q.id);
  const manual=input(s,'Hoặc mã câu theo trường (school:...) / mã câu đã biết'),canonical=input(s,'Mã câu gốc dùng chung cho các bản tương đương'),skills=skillsSelect(s,'Kỹ năng của câu',null),eq=input(s,'Nhóm tương đương đã được giáo viên xác nhận'),level=input(s,'Mức độ khó'),visual=input(s,'Đồ dùng (chỉ lớp 1–2)','select');for(const [v,t]of [['','Không có'],['sticks','Que tính'],['objects','Nhóm vật'],['numberline','Trục số'],['geometry','Hình học']])option(visual,t,v);
  const a=input(s,'Số ban đầu','number','0'),b=input(s,'Số thêm hoặc bớt','number','0'),operation=input(s,'Phép tính','select');option(operation,'Cộng','+');option(operation,'Trừ','-');const shape=input(s,'Hình dùng để đếm','select');for(const [v,t]of [['circle','Tròn'],['square','Vuông'],['triangle','Tam giác'],['rectangle','Chữ nhật']])option(shape,t,v);const count=input(s,'Số hình','number','1'),unit=input(s,'Đơn vị'),visualReviewed=input(s,'Tôi đã đối chiếu hình với dữ kiện và phép tính của câu','checkbox');
  s.append(node('p','Chỉ gắn đồ dùng sau khi đối chiếu đúng dữ kiện và phép tính. Không tự suy dữ kiện từ câu chữ.','journey-warning'),btn('Lưu gắn kết',async()=>{const key=manual.value.trim()||source.value;if(!key)throw Error('Chọn câu hoặc nhập mã câu đã có.');let v=null;if(visual.value)v=visual.value==='geometry'?{type:'geometry',shape:shape.value,count:Number(count.value),unit:unit.value}:{type:visual.value,a:Number(a.value),b:Number(b.value),operation:operation.value,unit:unit.value};await staffRequest('/tags',{sourceKey:key,canonicalKey:canonical.value||key,skills:selected(skills),equivalenceKey:eq.value,difficulty:level.value,visual:v,visualReviewed:visualReviewed.checked});await staffHome();}));
 }
 async function eventForm(old){
  const data=await editorMetadata('event'),s=formShell(old?'Sửa bản nháp':'Tạo đợt kiểm tra'),title=input(s,'Tên đợt','text',old?.title||''),kind=input(s,'Loại','select');for(const [v,t]of [['curriculum','Kiểm tra tháng theo chương trình'],['clc','Kiểm tra CLC theo tháng'],['graded','Thi CLC có giáo viên chấm']])option(kind,t,v);if(old)kind.value=old.kind;
  const grade=input(s,'Khối','select');for(let i=1;i<=5;i++)option(grade,'Lớp '+i,i);grade.value=old?.grade||5;
  const month=input(s,'Tháng','month',old?.month||''),opens=input(s,'Giờ mở (giờ Việt Nam)','datetime-local',localTime(old?.opens_at)),closes=input(s,'Giờ đóng','datetime-local',localTime(old?.closes_at)),results=input(s,'Giờ công bố kết quả','datetime-local',localTime(old?.results_at)),duration=input(s,'Thời gian làm bài (phút)','number',old?.duration_minutes||''),scope=input(s,'Phạm vi kiến thức đã học / mục tiêu','textarea',old?JSON.parse(old.review_json).scope:''),eq=input(s,'Mã ma trận tương đương (để trống nếu chưa xác nhận)','text',old?JSON.parse(old.snapshot_json).equivalenceKey:'');
  const assessor=input(s,'Người chấm','select');option(assessor,'Chưa phân công','');for(const p of staffData.staff)option(assessor,p.name,p.id);assessor.value=old?.assessor_id||'';
  const sourceType=input(s,'Nguồn đề','select');option(sourceType,'Đề theo trường đầy đủ nguồn','school');option(sourceType,'Các câu đã phát hành theo khối','versions');
  const paper=input(s,'Bản đề nguồn','select');for(const p of data.papers)option(paper,p.title+' · '+p.count+' câu',p.id);
  const versionList=input(s,'Chọn các câu đã phát hành (giữ Ctrl hoặc Command để chọn nhiều)','select');versionList.multiple=true;versionList.size=8;const fillVersions=()=>{versionList.replaceChildren();for(const q of data.versions.filter(q=>q.grade===Number(grade.value)))option(versionList,q.title,q.id);};fillVersions();grade.onchange=fillVersions;
  const questions=node('section');s.append(questions);let preview=null;
  s.append(btn('Xem câu và thiết lập thang điểm',async()=>{preview=await staffRequest('/source-preview',{grade:Number(grade.value),source:sourceType.value==='school'?{type:'school',id:paper.value}:{type:'versions',ids:selected(versionList).map(Number)}});renderItems(preview.questions);},true));
  const reviewed=input(s,'Tôi đã đối chiếu nguồn, đáp án, phạm vi và thang điểm','checkbox');reviewed.checked=old?JSON.parse(old.review_json).reviewed:false;
  const itemEditors=[];
  if(old){preview=JSON.parse(old.snapshot_json);const origin=preview.origin;if(origin.paperVersionId){sourceType.value='school';paper.value=origin.paperVersionId;}else{sourceType.value='versions';for(const o of versionList.options)o.selected=origin.ids.includes(Number(o.value));}renderItems(preview.questions);}
  function renderItems(rows){questions.replaceChildren();itemEditors.length=0;for(const q of rows){const f=node('fieldset',undefined,'journey-fieldset');f.append(node('legend',q.label));prompt(f,q.prompt);if(q.answer!==null&&q.answer!==undefined)f.append(node('p','Đáp án nguồn: '+q.answer));const sk=skillsSelect(f,'Kỹ năng đo được',grade.value,q.skills),rubrics=node('div');f.append(rubrics);const parts=[];const addPart=(r={label:'',maxPoints:1})=>{const row=node('div',undefined,'journey-grid'),label=input(row,'Ý / tiêu chí chấm','text',r.label),point=input(row,'Điểm tối đa','number',r.maxPoints),entry={label,point,row};parts.push(entry);row.append(btn('Bỏ ý',()=>{parts.splice(parts.indexOf(entry),1);row.remove();},true));rubrics.append(row);};for(const r of q.rubric)addPart(r);f.append(btn('Thêm ý trong thang điểm',()=>addPart(),true));questions.append(f);itemEditors.push({q,sk,parts});}}
  s.append(btn('Lưu bản nháp',async()=>{if(!preview)throw Error('Xem và thiết lập các câu trước khi lưu.');const items={};for(const item of itemEditors)items[item.q.sourceKey]={skills:selected(item.sk),rubric:item.parts.map(p=>({label:p.label.value,maxPoints:Number(p.point.value)}))};const value=await staffRequest('/events',{id:old?.id,revision:old?.revision,title:title.value,kind:kind.value,grade:Number(grade.value),month:month.value,opensAt:isoTime(opens.value),closesAt:isoTime(closes.value),resultsAt:isoTime(results.value),durationMinutes:Number(duration.value),scope:scope.value,equivalenceKey:eq.value,assessorId:assessor.value?Number(assessor.value):null,reviewed:reviewed.checked,source:sourceType.value==='school'?{type:'school',id:paper.value}:{type:'versions',ids:selected(versionList).map(Number)},items});await eventDetail(value.id);}));
 }
 function localTime(v){if(!v)return '';const d=new Date(v);return new Date(d.getTime()+7*3600000).toISOString().slice(0,16);}
 function isoTime(v){if(!v)throw Error('Điền đủ ngày giờ.');return new Date(v+':00+07:00').toISOString();}
 async function eventDetail(id){
  const data=await staffRequest('/events/'+id),e=data.event,s=formShell(e.title);chips(s,['Lớp '+e.grade,e.status,e.month]);s.append(node('p',JSON.parse(e.review_json).scope),status());
  if(staffData.admin){const actions=node('div',undefined,'journey-actions');if(e.status==='draft')actions.append(btn('Sửa nháp',()=>eventForm(e),true),btn('Công bố đợt kiểm tra',async()=>{await staffRequest('/events/'+id+'/publish',{revision:e.revision});await eventDetail(id);}));s.append(actions);
   const roster=card('Danh sách được tham gia thi có chấm'),ids=input(roster,'Mã hồ sơ học sinh, ngăn cách bằng dấu phẩy','text',data.roster.join(', '));roster.append(node('p','Chỉ thêm học sinh đã được xác nhận quyền tham gia. Không tự tạo thanh toán hoặc trừ tiền.','journey-meta'),btn('Thêm vào danh sách',async()=>{const studentIds=ids.value.split(',').map(s=>Number(s.trim())).filter(Boolean);await staffRequest('/events/'+id+'/roster',{studentIds});await eventDetail(id);},true));s.append(roster);
   const correction=card('Buổi chữa chung'),start=input(correction,'Giờ bắt đầu (Việt Nam)','datetime-local',localTime(data.correction?.starts_at)),end=input(correction,'Giờ kết thúc','datetime-local',localTime(data.correction?.ends_at)),location=input(correction,'Liên kết phòng học HTTPS / trang trên website','text',data.correction?.location||''),notes=input(correction,'Hướng dẫn tham gia','textarea',data.correction?.notes||'');correction.append(btn('Lưu lịch chữa chung',async()=>{await staffRequest('/events/'+id+'/correction',{startsAt:isoTime(start.value),endsAt:isoTime(end.value),location:location.value,notes:notes.value});await eventDetail(id);},true));s.append(correction);
  }
  s.append(node('h3','Bài làm'));if(!data.attempts.length)empty(s,'Chưa có học sinh bắt đầu đợt này.');
  for(const a of data.attempts){const row=card(a.name+(a.first?' · Lần đầu':' · Ôn lại'));row.append(node('p',a.submittedAt?'Nộp '+date(a.submittedAt)+(a.publishedAt?' · Đã đặt công bố':' · Chưa công bố'):'Đang làm'),btn('Mở và chấm',()=>markForm(a.id),true));s.append(row);}
 }
 async function markForm(id){
  const data=await staffRequest('/attempts/'+id),a=data.attempt,s=formShell('Chấm bài · '+a.title);s.append(node('p',a.submittedAt?'Nộp '+date(a.submittedAt):'Bài đang làm; chưa được chấm.'),status());const editors=[];
  for(const [i,q]of a.questions.entries()){const f=node('fieldset',undefined,'journey-fieldset');f.append(node('legend',q.label));prompt(f,q.prompt);f.append(node('h3','Bài học sinh'),node('pre',a.answers[String(i)]||'Chưa có bài gõ'));
   for(const file of q.files){const l=node('a',file.filename,'btn outline');l.href='/api/staff/learning-journey/attempts/'+id+'/files/'+file.id;l.target='_blank';l.rel='noopener';f.append(l);}
   if(q.answer!==null&&q.answer!==undefined)f.append(node('p','Đáp án nguồn: '+q.answer));prompt(f,q.solution);
   const parts=q.rubric.map((r,j)=>{const n=input(f,r.label+' · tối đa '+r.maxPoints,'number',a.marks?.[i]?.parts?.[j]??'');n.min='0';n.max=String(r.maxPoints);n.step='0.01';return n;}),comment=input(f,'Nhận xét có dẫn chứng','textarea',a.marks?.[i]?.comment||''),errors=input(f,'Nhóm lỗi (ngăn cách dấu phẩy)','text',a.marks?.[i]?.errors?.join(', ')||'');s.append(f);editors.push({parts,comment,errors});
  }
  const publish=input(s,'Công bố khi đến thời điểm trả bài','checkbox');s.append(btn('Lưu điểm và nhận xét',async()=>{const marks=editors.map(e=>{if(e.parts.some(p=>p.value===''))throw Error('Chấm đủ từng ý trước khi lưu.');return {parts:e.parts.map(p=>Number(p.value)),comment:e.comment.value,errors:e.errors.value.split(',').map(x=>x.trim()).filter(Boolean)};});await staffRequest('/attempts/'+id+'/mark',{revision:a.revision,marks,publish:publish.checked});await eventDetail(a.eventId);}));
 }
 let noticeCache=null,noticePending=null,lastNoticeTry=0;
 const noticeIdentity=()=>typeof PlatformAPI!=='undefined'&&PlatformAPI.snapshot.authenticated&&PlatformAPI.snapshot.account?.id&&(!global.FamilyProfiles?.state.authenticated||global.FamilyProfiles.profileOf().type==='child')?{owner:PlatformAPI.snapshot.account.id,context:PlatformAPI.familyContext}:null;
 const sameNoticeOwner=(identity)=>{const current=noticeIdentity();return current&&identity&&current.owner===identity.owner&&current.context===identity.context;};
 function paintNoticeBadges(){
  const valid=noticeCache&&sameNoticeOwner(noticeCache),count=valid?noticeCache.data.unreadCount:0;
  for(const tab of document.querySelectorAll('.app-bottom-tab[href="/tai-khoan/"]')){let badge=tab.querySelector('.j-unread-badge');if(!badge){badge=node('span','','j-unread-badge');badge.setAttribute('aria-hidden','true');tab.append(badge);}badge.hidden=!count;const label=count>99?'99+':String(count);if(badge.textContent!==label)badge.textContent=label;const aria=count?'Cá nhân, '+count+' thông báo chưa đọc':'Cá nhân';if(tab.getAttribute('aria-label')!==aria)tab.setAttribute('aria-label',aria);}
 }
 function clearNoticeCache(){noticeCache=null;noticePending=null;lastNoticeTry=0;paintNoticeBadges();for(const host of document.querySelectorAll('[data-journey-feed]'))host.replaceChildren();}
 async function loadNotices(force=false,requireRows=false){
  const full=requireRows||location.pathname==='/tai-khoan/'||Boolean(document.querySelector('[data-journey-personal]'));
  const identity=noticeIdentity();if(!identity){paintNoticeBadges();return null;}
  if(noticePending){const data=await noticePending;return full&&!data?.rows?loadNotices(force,true):data;}
  if(!force&&noticeCache&&sameNoticeOwner(noticeCache)&&(!full||noticeCache.data.rows)&&Date.now()-noticeCache.at<300000){paintPersonalNotices();return noticeCache.data;}
  if(Date.now()-lastNoticeTry<1000&&(!full||noticeCache?.data.rows))return null;lastNoticeTry=Date.now();
  const pending=(async()=>{try{const read=()=>PlatformAPI.request(full?'learning-journey/notifications':'learning-journey/notification-count',undefined,{owner:identity.owner,expectedFamilyContext:identity.context});const data=full?await read():await(global.BackgroundWork?.readCount('journey',read,{force})||read());if(!data)return null;if(!sameNoticeOwner(identity))return null;noticeCache={...identity,data,at:Date.now()};paintPersonalNotices();return data;}catch(e){if(sameNoticeOwner(identity))for(const host of document.querySelectorAll('[data-journey-feed]')){host.replaceChildren(node('p','Chưa tải được thông báo. Con vẫn có thể mở danh sách kiểm tra.','j-subtitle'));}}finally{if(noticePending===pending)noticePending=null;}})();noticePending=pending;return pending;
 }
 async function readNoticeRows(rows){
  if(!rows.length)return;const identity=noticeIdentity();if(!identity)throw Error('Hồ sơ học sinh vừa thay đổi.');
  const data=await PlatformAPI.request('learning-journey/notifications/read',{keys:rows.map(r=>r.key)},{owner:identity.owner,expectedFamilyContext:identity.context});
  if(!sameNoticeOwner(identity))throw Error('Hồ sơ học sinh vừa thay đổi.');noticeCache={...identity,data,at:Date.now()};global.BackgroundWork?.publish('journey',data);paintPersonalNotices();
 }
 async function acknowledgeNotice(kind,id){const data=await loadNotices(false,true);if(!data)return;const rows=data.rows.filter(r=>r.unread&&(kind==='result'?r.attemptId===id:r.eventId===id));await readNoticeRows(rows);}
 function paintPersonalNotices(){
  paintNoticeBadges();if(!noticeCache||!sameNoticeOwner(noticeCache))return;
  const data=noticeCache.data;if(!data.rows)return;
  for(const host of document.querySelectorAll('[data-journey-personal]')){
   if(host.dataset.noticeVersion===JSON.stringify([noticeCache.owner,noticeCache.context,data.rows.map(r=>[r.key,r.unread])]))continue;
   host.dataset.noticeVersion=JSON.stringify([noticeCache.owner,noticeCache.context,data.rows.map(r=>[r.key,r.unread])]);
   const badge=host.querySelector('[data-journey-count]'),feed=host.querySelector('[data-journey-feed]');badge.hidden=!data.unreadCount;badge.textContent=data.unreadCount+' mới';feed.replaceChildren();
   if(!data.rows.length){feed.append(node('p','Chưa có đề mới hoặc kết quả mới.','j-subtitle'));continue;}
   const summary=node('p',data.newEvents+' đề mới · '+data.newResults+' kết quả mới','j-notice-summary');feed.append(summary);
   for(const row of data.rows.slice(0,3)){const item=node('article',undefined,'j-notice-row'+(row.unread?' unread':'')),copy=node('div');copy.append(node('strong',row.title),node('p',row.body+' · '+date(row.date),'j-subtitle'));const identity={owner:noticeCache.owner,context:noticeCache.context};const action=btn(row.action,async()=>{if(!sameNoticeOwner(identity))throw Error('Hồ sơ vừa thay đổi.');await readNoticeRows([row]);if(sameNoticeOwner(identity))location.assign(row.href);},!row.unread);item.append(copy,action);feed.append(item);}
  }
 }
 for(const event of ['family-access-invalidated','family-profile-changed','family-guest'])addEventListener(event,clearNoticeCache);
 addEventListener('family-state-updated',()=>{if(noticeCache&&!sameNoticeOwner(noticeCache))clearNoticeCache();loadNotices();});
 addEventListener('focus',()=>loadNotices());document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')loadNotices();});
 addEventListener('5bmath-count-shared',event=>{const identity=noticeIdentity();if(event.detail?.scope!=='journey'||!identity)return;noticeCache={...identity,data:event.detail.value,at:Date.now()};paintNoticeBadges();});
 addEventListener('5bmath-count-invalidated',event=>{if(event.detail?.scope==='journey'){noticeCache=null;lastNoticeTry=0;loadNotices(true);}});
 setInterval(()=>{if(document.visibilityState==='visible')loadNotices();},300000);

 async function boot(){
  if(document.querySelector('#journey-student')){try{await global.FamilyProfiles?.init();const s=await PlatformAPI.request('session?view=identity');if(!s.authenticated)throw Error('Em hãy đăng nhập và chọn hồ sơ học sinh.');if(PlatformAPI.familyState?.activeProfile?.type==='parent')throw Error('Chọn hồ sơ học sinh để mở kiểm tra trong mục Cá nhân.');const route=async()=>{const id=new URLSearchParams(location.hash.slice(1)).get('attempt');try{if(id&&/^[a-f0-9]{32}$/.test(id))await openAttempt(id);else{await studentHome();const eventId=new URLSearchParams(location.hash.slice(1)).get('event');if(eventId)document.getElementById('journey-event-'+eventId)?.scrollIntoView({block:'start'});}}catch(e){content().replaceChildren(node('p',e.message,'journey-status error'),link('Mở gia đình','/gia-dinh/'));}};addEventListener('hashchange',route);await route();}catch(e){content().replaceChildren(node('p',e.message,'journey-status error'),link('Mở gia đình','/gia-dinh/'));}}
  if(document.querySelector('#journey-staff')){try{const response=await fetch('/api/staff/session',{credentials:'same-origin',cache:'no-store'}),session=await response.json();if(!session.authenticated)throw Error('Đăng nhập tài khoản nhân sự trước khi mở trang này.');staffCsrf=session.csrf;await staffHome();}catch(e){content().replaceChildren(node('p',e.message,'journey-status error'),link('Đăng nhập nhân sự','/quan-tri/'));}}
 }
 const visualsObserver=new MutationObserver(()=>{paintNoticeBadges();if((document.querySelector('[data-journey-personal]')||document.querySelector('.app-bottom-tab[href="/tai-khoan/"]'))&&!noticePending)loadNotices();for(const h of document.querySelectorAll('[data-journey-visual]:not([data-mounted])')){h.dataset.mounted='1';try{const spec=JSON.parse(h.dataset.journeyVisual);global.VisualManipulatives.mount(h,spec,async()=>{await PlatformAPI.request('learning-journey/assistance',{examId:spec.examId,position:spec.position});});}catch(e){h.textContent=e.message;}}});visualsObserver.observe(document.documentElement,{childList:true,subtree:true});
 global.LearningJourney={mountParent,refreshNotices:()=>loadNotices(true)};if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot,{once:true});else boot();
})(typeof globalThis!=='undefined'?globalThis:this);
