'use strict';
(() => {
  const view = document.getElementById('family-view'), notice = document.getElementById('family-status'), profiles = window.FamilyProfiles;
  if (!view || !profiles) return;
  let busy = false, currentPage = '', protectedPage = false, suspended = null, childManagement = null, parentGameUsage = null;
  const gameNames = {duel: 'Đấu trí', boss: 'Boss chung', capture_flag: 'Cướp Cờ'};
  const gameLimitIds = Object.keys(gameNames);
  const gameLimitsAction = 'children/game-limits';
  const gameUsageUnavailable = 'Chưa xem được lượt chơi.';
  const gameUsageLoading = 'Đang cập nhật lượt chơi…';
  function resetTokenFromLocation(){const values=new URLSearchParams(location.hash.slice(1)).getAll('token');return values.length===1?values[0]:'';}
  let resetToken = resetTokenFromLocation();
  if(new URLSearchParams(location.hash.slice(1)).has('token'))history.replaceState(null,'','/gia-dinh/?mode=reset'+location.hash);
  function leaveReset(target){resetToken='';history.replaceState(null,'',target);}
  const state = () => profiles.state, config = () => profiles.config;
  const node = (tag,text,cls) => { const n=document.createElement(tag); if(text !== undefined) n.textContent=String(text); if(cls)n.className=cls; return n; };
  function status(message='',error=false){notice.textContent=message;notice.dataset.error=String(error);}
  function syncShellView(){const map={parent:'overview','add-child':'addchild',devices:'account',account:'account',password:'account','delete-account':'account','logout-all':'account','parent-pin':'account','child-pin':'overview',cart:'cart','cart-locked':'cart'};if(state().authenticated)window.AppShell?.setView({role:'parent',view:map[currentPage]||'overview'});}
  function clear(page,privatePage=false){document.body.classList.remove('family-first-child');document.body.classList.toggle('family-auth',['login','register','forgot','reset','create-password'].includes(page));closeChildManagement(false);clearParentGameUsage();if(currentPage==='cart')window.FamilyCart?.unmount();view.replaceChildren();status();currentPage=page;view.dataset.familyLayout=page;protectedPage=privatePage;syncShellView();}
  function title(text,help){
    const heading=node('div',undefined,'family-layout-title'),copy=node('div');
    copy.append(node('h2',text));if(help)copy.append(node('p',help));heading.append(copy);
    view.append(heading);
  }
  function button(text,action,cls=''){return UIControls.create(document,text,{className:cls,onClick:()=>run(action)});}
  function link(text,href){const a=node('a',text);a.href=href;return a;}
  function actions(...items){const row=node('div',undefined,'family-actions');row.append(...items);view.append(row);}
  function field(form,label,name,type='text',attrs={}){const wrap=node('label',undefined,'family-field'),input=node('input');input.type=type;input.name=name;input.required=attrs.required!==false;for(const [key,value] of Object.entries(attrs))if(key!=='required')input.setAttribute(key,value);wrap.append(node('span',label),input);form.append(wrap);return input;}
  function check(form,text,name,required=false,checked=false){const label=node('label',undefined,'family-check'),input=node('input');input.type='checkbox';input.name=name;input.required=required;input.checked=checked;label.append(input,node('span',text));form.append(label);return input;}
  function requestKey(){if(typeof crypto.randomUUID==='function')return crypto.randomUUID();const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;const hex=Array.from(bytes,n=>n.toString(16).padStart(2,'0')).join('');return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);}
  function form(onSubmit,text){const f=node('form',undefined,'family-form'),submit=UIControls.create(document,text,{type:'submit'});f.addEventListener('submit',event=>{event.preventDefault();if(!f.reportValidity())return;const data=Object.fromEntries(new FormData(f));data.requestKey=f.requestKey ||= requestKey();run(()=>onSubmit(data,f));});return {f,submit};}
  async function run(action){if(busy)return;busy=true;status('Đang xử lý…');view.setAttribute('aria-busy','true');const buttons=[...view.querySelectorAll('button')].map(b=>({node:b,disabled:b.disabled,busy:b.getAttribute('aria-busy')}));buttons.forEach(({node:b,disabled})=>{b.disabled=true;if(!disabled)b.setAttribute('aria-busy','true');});try{await action();if(notice.textContent==='Đang xử lý…')status();}catch(e){if(e.code==='family_password_setup_required'){await profiles.refresh().catch(()=>{});if(state().authenticated)createPassword();else login();}else if(e.familyAccessChanged){clearParentGameUsage();suspended=null;view.replaceChildren();protectedPage=false;title('Hồ sơ vừa thay đổi','Mở lại để dùng đúng hồ sơ trên máy này.');actions(button('Mở gia đình',async()=>{await profiles.refresh();await home();},'secondary'));}else if(e.status===401&&state().authenticated===false){login();}status(e.message||'Chưa thể kết nối. Vui lòng thử lại.',true);}finally{busy=false;view.removeAttribute('aria-busy');buttons.forEach(({node:b,disabled,busy})=>{b.disabled=disabled;if(busy===null)b.removeAttribute('aria-busy');else b.setAttribute('aria-busy',busy);});}}
  function legal(data){return {accepted:data.consent==='on',version:config().legalVersion,name:data.parentName||state().family?.parentName||state().family?.name||'Phụ huynh',contact:data.email||state().family?.email||'',role:'parent'};}
  async function api(action,data){return profiles.request(action,data);}
  function authBrand(){}
  function authField(form,label,name,type,attrs){const input=field(form,label,name,type,attrs);input.placeholder=label;input.setAttribute('aria-label',label);input.parentElement.classList.add('family-auth-field');return input;}
  function authPasswordToggles(f){f.querySelectorAll('input[type=password]').forEach(input=>{const holder=node('span',undefined,'family-password-wrap'),toggle=button('Hiện',()=>{const show=input.type==='password';input.type=show?'text':'password';toggle.textContent=show?'Ẩn':'Hiện';toggle.setAttribute('aria-label',(show?'Ẩn ':'Hiện ')+(input.name==='confirm'?'mật khẩu nhập lại':'mật khẩu'));toggle.setAttribute('aria-pressed',String(show));},'family-password-toggle');toggle.setAttribute('aria-label','Hiện '+(input.name==='confirm'?'mật khẩu nhập lại':'mật khẩu'));toggle.setAttribute('aria-pressed','false');input.replaceWith(holder);holder.append(input,toggle);});}
  function googleMark(){
    const ns='http://www.w3.org/2000/svg',mark=document.createElementNS(ns,'svg');mark.setAttribute('viewBox','0 0 48 48');mark.setAttribute('class','family-google-mark');mark.setAttribute('aria-hidden','true');mark.setAttribute('focusable','false');
    for(const [fill,d] of [['#4285F4','M43.61 24.46c0-1.36-.12-2.66-.35-3.92H24v7.42h11a9.4 9.4 0 0 1-4.08 6.15v5.1h6.6c3.86-3.56 6.09-8.8 6.09-14.75Z'],['#34A853','M24 44c5.5 0 10.1-1.82 13.47-4.94l-6.6-5.1c-1.82 1.22-4.14 1.95-6.87 1.95-5.3 0-9.8-3.58-11.41-8.4H5.77v5.27A20 20 0 0 0 24 44Z'],['#FBBC05','M12.59 27.51A12 12 0 0 1 11.96 24c0-1.22.22-2.4.63-3.51v-5.27H5.77A20 20 0 0 0 4 24c0 3.22.77 6.27 1.77 8.78l6.82-5.27Z'],['#EA4335','M24 12.09c3 0 5.69 1.03 7.81 3.05l5.86-5.86C34.09 5.96 29.5 4 24 4A20 20 0 0 0 5.77 15.22l6.82 5.27c1.6-4.82 6.11-8.4 11.41-8.4Z']]){const path=document.createElementNS(ns,'path');path.setAttribute('fill',fill);path.setAttribute('d',d);mark.append(path);}return mark;
  }
  function createPassword(){
    clear('create-password');title('Tạo mật khẩu');authBrand();
    const {f,submit}=form(async data=>{
      if(data.password!==data.confirm)throw new Error('Hai lần nhập mật khẩu chưa khớp.');
      await api('password/setup',{newPassword:data.password,confirmPassword:data.confirm});f.reset();history.replaceState(null,'','/gia-dinh/');return home();
    },'Tiếp tục');
    authField(f,'Mật khẩu','password','password',{minlength:6,maxlength:128,autocomplete:'new-password'});
    authField(f,'Nhập lại mật khẩu','confirm','password',{minlength:6,maxlength:128,autocomplete:'new-password'});
    authPasswordToggles(f);f.append(submit);view.append(f);
  }
  function login(register=false){
    clear(register?'register':'login');title(register?'Đăng ký':'Đăng nhập');authBrand();
    if(register)view.append(node('p','Tặng 7 ngày gói VIP+ cho hồ sơ con đầu tiên.','family-help'));
    const tabs=node('div',undefined,'family-tabs');tabs.append(button('Đăng nhập',()=>login(false),register?'secondary':''),button('Đăng ký 5BMath',()=>login(true),register?'':'secondary'));view.append(tabs);
    tabs.querySelectorAll('button').forEach((b,index)=>b.setAttribute('aria-pressed',String(index===(register?1:0))));
    const {f,submit}=form(async data=>{
      const identifier=String(data.email||'').trim();
      if(!register&&!identifier.includes('@')){
        const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),20000);
        try{
          const response=await fetch('/api/v1/auth/login?view=identity',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json','Content-Type':'application/json'},body:JSON.stringify({login:identifier,password:data.password}),signal:controller.signal});
          let result;try{result=await response.json();}catch{throw new Error('Máy chủ chưa sẵn sàng. Vui lòng thử lại.');}
          if(!response.ok)throw new Error(result.error||'Chưa thể đăng nhập. Vui lòng thử lại.');
          f.reset();
          location.assign(result.principal==='staff'?(result.user?.role==='admin'?'/quan-tri/':'/giao-vien/'):'/tai-khoan/');
          return;
        }catch(error){
          if(error.name==='AbortError'||error instanceof TypeError)throw new Error('Kết nối bị gián đoạn. Vui lòng thử lại.');
          throw error;
        }finally{clearTimeout(timeout);}
      }
      const payload={email:identifier,password:data.password,remember:true};
      if(register){if(data.password!==data.confirm)throw new Error('Hai lần nhập mật khẩu chưa khớp.');Object.assign(payload,{requestKey:data.requestKey,legalConsent:legal({...data,consent:'on'}),referralCode:data.referralCode||''});}
      await api(register?'register':'login',payload);
      f.reset();if(state().onboarding?.needsPassword)return createPassword();if(state().onboarding?.needsChild||!state().children?.length)return addChild(true);
      if(profiles.profileOf().type==='child'&&new URLSearchParams(location.search).get('view')!=='cart')return location.assign(profiles.destination());
      return home();
    },register?'Tạo tài khoản':'Đăng nhập');
    authField(f,register?'Email của ba mẹ':'Email hoặc tên đăng nhập','email',register?'email':'text',{autocomplete:'username',autocapitalize:'none',spellcheck:'false',maxlength:254});
    authField(f,register?'Mật khẩu 5BMath (từ 6 ký tự)':'Mật khẩu 5BMath','password','password',{autocomplete:register?'new-password':'current-password',minlength:register?6:1,maxlength:128});
    if(register){authField(f,'Nhập lại mật khẩu','confirm','password',{autocomplete:'new-password',minlength:6,maxlength:128});const code=authField(f,'Mã giới thiệu (không bắt buộc)','referralCode','text',{required:false,maxlength:12,autocomplete:'off',autocapitalize:'characters',spellcheck:'false'});code.value=new URLSearchParams(location.search).get('ref')||'';}
    else f.append(button('Lấy lại mật khẩu',forgotPassword,'family-text-button'));
    authPasswordToggles(f);
    f.append(submit);view.append(f);
    const google=button('Tiếp tục với Google',async()=>{
      if(!config().google?.available){status(config().google?.reason||'Đăng ký Google đang chờ kết nối.');return;}
      google.disabled=true;
      try{const data=await api('google/start',{acceptedTerms:true,legalVersion:config().legalVersion,referralCode:register?String(new FormData(f).get('referralCode')||''):''});location.assign(data.url);}catch(e){status(e.message);google.disabled=false;}
    },'family-google-button');
    google.prepend(googleMark());
    const group=node('div',undefined,'family-google-signup');group.append(node('span','hoặc'),google);
    view.append(group);
    const googleError=new URLSearchParams(location.search).get('google');
    if(googleError){const messages={existing:'Email này đã có tài khoản 5BMath. Ba mẹ vui lòng đăng nhập bằng mật khẩu hiện có; hệ thống không tự ghép tài khoản.',cancelled:'Ba mẹ đã hủy đăng nhập Google.',unavailable:'Đăng ký Google đang chờ kết nối.',terms_changed:'Điều khoản vừa đổi. Ba mẹ vui lòng thử lại.',failed:'Chưa thể đăng nhập Google. Ba mẹ vui lòng thử lại.'};status(messages[googleError]||messages.failed);history.replaceState(null,'','/gia-dinh/');}

  }
  async function home(){
    if(new URLSearchParams(location.search).get('mode')==='forgot')return forgotPassword();
    const requestedView=new URLSearchParams(location.search).get('view');
    if(resetToken||new URLSearchParams(location.search).get('reset')==='1'||new URLSearchParams(location.search).get('mode')==='reset')return resetPassword();
    if(!state().authenticated){if(resetToken||new URLSearchParams(location.search).get('mode')==='reset'||new URLSearchParams(location.search).get('reset')==='1')return resetPassword();return login(new URLSearchParams(location.search).get('mode')==='register');}
    if(state().onboarding?.needsPassword)return createPassword();
    const parentLanding=['parent','overview','account','devices','cart'].includes(requestedView)&&state().scope==='parent_full'&&profiles.profileOf().type==='parent';
    if((state().onboarding?.needsChild||!state().children?.length)&&!parentLanding)return addChild(true);

    if(requestedView==='cart'){
      if(state().device?.childOnly){clear('cart-locked');title('Giỏ hàng gia đình','Ba mẹ mở giỏ trên thiết bị được phép dùng hồ sơ phụ huynh.');return;}
      if(state().scope!=='parent_full'){lockedShell('cart');return profiles.open({target:'parent',stay:true,onSuccess:()=>navigate('cart',false)});}
      return navigate('cart',false);
    }
    if(profiles.profileOf().type==='parent'||['parent','overview','addchild','devices','account'].includes(requestedView))return full(()=>navigate(requestedView||'overview',false));
    clear('profiles');title('Mình dùng hồ sơ nào?','Mỗi con có góc học riêng. Chọn hồ sơ của con để vào học.');
    const grid=node('div',undefined,'family-grid');
    if(!state().device?.childOnly){const b=button('',()=>profiles.open({target:'parent',stay:true,onSuccess:()=>{history.replaceState(null,'','/gia-dinh/?view=parent');return parent();}}),'family-child');b.append(profiles.avatar({type:'parent'}),node('strong','Góc Phụ Huynh'));grid.append(b);}
    for(const child of state().children||[]){const b=button('',()=>profiles.open({target:{type:'child',childId:child.id}}),'family-child');b.dataset.childId=String(child.id);b.append(profiles.avatar({type:'child',childId:child.id}),node('strong',child.nickname||child.name),node('span','Lớp '+child.grade));grid.append(b);}view.append(grid);
    actions(button('Đăng xuất máy này',logout,'secondary'));
  }
  function full(next){if(state().onboarding?.needsPassword)return createPassword();return state().scope==='parent_full'?next():profiles.open({target:'parent',stay:true,onSuccess:next});}
  function parentGate(){if(state().scope==='parent_full')return parent();lockedShell();profiles.open({target:'parent',stay:true,onSuccess:parent});}
  function lockedShell(page){clearParentGameUsage();view.replaceChildren();status();currentPage=page==='cart'?'cart-locked':'parent-locked';protectedPage=false;syncShellView();title(page==='cart'?'Giỏ hàng gia đình':'Góc Phụ Huynh','Nhập mật khẩu 5BMath để tiếp tục.');actions(button('Mở bằng mật khẩu',()=>profiles.open({target:'parent',stay:true,onSuccess:restoreParent})),button('Chọn hồ sơ',()=>profiles.open(),'secondary'));}
  function membershipLabel(value){return typeof value==='string'?value:value?.label||value?.name||value?.tier||value?.membership||'Chưa có thông tin';}
  function canReadGameUsage(context) {
    const s = state();
    return s.authenticated && s.scope === 'parent_full' && !s.parentLocked && !s.device?.childOnly &&
      profiles.profileOf(s).type === 'parent' && typeof context === 'string' && context !== '' && s.context === context;
  }
  function ownsGameUsageChild(childId) {
    return state().children?.some(child => String(child.id) === childId);
  }
  function isCurrentGameUsage(batch) {
    return parentGameUsage === batch && currentPage === 'parent' && protectedPage &&
      batch.familyId === state().family?.id && canReadGameUsage(batch.context);
  }
  function makeGameUsageCard(childId) {
    const region = node('section', undefined, 'family-game-usage');
    region.dataset.parentGameUsage = '';
    const heading = node('h4', 'Lượt chơi hôm nay');
    heading.id = 'family-game-usage-' + childId;
    region.setAttribute('aria-labelledby', heading.id);
    const feedback = node('p', undefined, 'family-game-usage-status');
    feedback.dataset.gameUsageStatus = '';
    feedback.setAttribute('role', 'status');
    const list = node('dl', undefined, 'family-game-usage-list');
    list.hidden = true;
    const rows = Object.entries(gameNames).map(([id, name]) => {
      const row = node('div'), pair = node('dd');
      const used = node('span'), remaining = node('span');
      row.dataset.gameId = id;
      used.dataset.gameUsed = '';
      remaining.dataset.gameRemaining = '';
      pair.append(used, remaining);
      row.append(node('dt', name), pair);
      list.append(row);
      return {id, used, remaining};
    });
    region.append(heading, feedback, list);
    return {region, feedback, list, rows};
  }
  function renderGameUsage(card, games, message = gameUsageUnavailable) {
    const ordered = Array.isArray(games) && gameLimitIds.map(id => games.find(game => game?.id === id));
    const ready = Boolean(ordered && ordered.every(game => game && Number.isSafeInteger(game.used) && game.used >= 0 &&
      (game.limit === null ? game.remaining === null : Number.isSafeInteger(game.limit) && game.limit >= 0 &&
        game.remaining === Math.max(0, game.limit - game.used))));
    card.list.hidden = !ready;
    card.feedback.hidden = ready;
    const feedbackText = ready ? '' : message;
    if (card.feedback.textContent !== feedbackText) card.feedback.textContent = feedbackText;
    for (const [index, row] of card.rows.entries()) {
      const game = ready ? ordered[index] : null;
      const usedText = game ? `Đã chơi ${game.used} lượt` : '';
      const remainingText = !game ? '' : game.remaining === null ? 'Không giới hạn' : `Còn ${game.remaining} lượt`;
      if (row.used.textContent !== usedText) row.used.textContent = usedText;
      if (row.remaining.textContent !== remainingText) row.remaining.textContent = remainingText;
      row.remaining.classList.toggle('is-exhausted', game?.remaining === 0);
    }
    return ready;
  }
  function clearParentGameUsage() {
    const batch = parentGameUsage;
    parentGameUsage = null;
    if (!batch) return;
    batch.read?.abort();
    clearTimeout(batch.rollover);
    for (const card of batch.cards.values()) {
      renderGameUsage(card, null);
      card.region.hidden = true;
    }
  }
  function expireGameUsage(batch) {
    batch.day = null;
    for (const card of batch.cards.values()) renderGameUsage(card, null, gameUsageLoading);
  }
  function applyGameUsage(batch, clock, childUsage) {
    const msUntilReset = Date.parse(clock?.resetsAt) - Date.parse(clock?.serverTime);
    const hasClock = /^\d{4}-\d{2}-\d{2}$/.test(clock?.day) && clock.timeZone === 'Asia/Ho_Chi_Minh' &&
      msUntilReset > 0 && msUntilReset <= 86400000;
    if (hasClock) {
      batch.day = clock.day;
      batch.deadline = performance.now() + msUntilReset;
      clearTimeout(batch.rollover);
      batch.rollover = setTimeout(() => {
        if (!isCurrentGameUsage(batch)) return;
        expireGameUsage(batch);
        refreshParentGameUsage();
      }, msUntilReset);
    }
    const byChild = new Map(Array.isArray(childUsage) ? childUsage.map(item => [String(item?.childId), item]) : []);
    for (const [id, card] of batch.cards) {
      if (!ownsGameUsageChild(id)) continue;
      const entry = byChild.get(id);
      card.region.hidden = false;
      renderGameUsage(card, hasClock && (!entry?.day || entry.day === batch.day) ? entry?.games : null);
    }
  }
  async function refreshParentGameUsage() {
    const batch = parentGameUsage;
    if (!batch || !batch.cards.size || !isCurrentGameUsage(batch) || batch.read || childManagement?.saving ||
        document.visibilityState === 'hidden') return;
    if (batch.day && performance.now() >= batch.deadline) expireGameUsage(batch);
    const read = new AbortController();
    batch.read = read;
    try {
      const data = await profiles.request('parent/game-limits', undefined, {signal: read.signal, expectedContext: batch.context});
      if (isCurrentGameUsage(batch) && !read.signal.aborted) applyGameUsage(batch, data, data.children);
    } catch (error) {
      if (!isCurrentGameUsage(batch) || read.signal.aborted) return;
      if (error.code === 'family_parent_pin_required') {
        clearParentGameUsage();
        closeChildManagement(false);
        profiles.refresh().catch(() => {});
      } else {
        for (const card of batch.cards.values()) renderGameUsage(card, null);
      }
    } finally {
      if (batch.read === read) batch.read = null;
    }
  }
  async function parent(){
    if(state().scope!=='parent_full')return parentGate();
    const context = state().context;
    const result = await profiles.request('parent/overview', undefined, {expectedContext: context});
    if (!canReadGameUsage(context)) return;
    clear('parent',true);title('Các con','Theo dõi việc học và lượt chơi hôm nay của từng con. Lượt chơi tính cả phòng chờ đã tham gia.');
    const batch = {context, familyId: state().family?.id, cards: new Map(), day: null, deadline: 0, rollover: null, read: null};
    parentGameUsage = batch;
    for(const entry of result.overview||result.children||state().children||[]){
      const profile=state().children?.find(item=>String(item.id)===String(entry.id));
      const child={...profile,...entry,pinSet:typeof profile?.pinSet==='boolean'?profile.pinSet:entry.pinSet};
      const card=node('section',undefined,'family-child-card'),head=node('div',undefined,'family-child-summary');
      const childTitle = node('h3', child.nickname || child.name);
      childTitle.id = 'family-child-name-' + child.id;
      card.setAttribute('aria-labelledby', childTitle.id);
      card.dataset.childId = String(child.id);
      head.append(profiles.avatar({type:'child',childId:child.id}), childTitle);
      const identity=node('div',undefined,'family-layout-child-identity');identity.append(childTitle,node('p','Lớp '+child.grade,'family-child-meta'));if(child.membership)identity.append(node('p','Gói học: '+membershipLabel(child.membership),'family-badge'));head.append(identity);card.append(head);
      const creditPanel=node('section',undefined,'family-credit-summary');
      creditPanel.append(node('h4','Lượt xuất của con'));
      const creditList=node('dl',undefined,'family-daily-summary');
      for(const [kind,label] of [['question_advanced','Câu Nâng cao'],['question_thinking','Câu Tư duy'],['exam_general','Đề chung'],['exam_school','Đề theo trường']]){
        const count=child.entitlements?.balances?.[kind]?.remaining;
        const item=node('div');item.append(node('dt',label),node('dd',Number.isSafeInteger(count)&&count>=0?String(count):'Chưa tải được'));
        creditList.append(item);
      }
      creditPanel.append(creditList,node('p','Lượt câu và lượt đề được sử dụng riêng.','family-help'));card.append(creditPanel);
      const summary=child.today;
      card.insertBefore(node('h4','Hôm nay con đã học'),creditPanel);
      if(summary){const dl=node('dl',undefined,'family-daily-summary');for(const [label,value]of [['Bài học',summary.completedLessons],['Câu luyện tập',summary.answeredQuestions],['Bài kiểm tra',summary.submittedExams]]){const group=node('div');group.append(node('dt',label),node('dd',Number.isFinite(value)?String(value):'Chưa có dữ liệu'));dl.append(group);}card.insertBefore(dl,creditPanel);}
      else card.append(node('p','Chưa có dữ liệu tổng kết hôm nay.','family-help'));
      const usageCard = makeGameUsageCard(String(child.id));
      batch.cards.set(String(child.id), usageCard);
      card.append(usageCard.region);
      const manage = node('button', 'Quản lý', 'secondary');
      manage.type = 'button';
      manage.dataset.manageChildId = String(child.id);
      manage.setAttribute('aria-haspopup', 'dialog');
      manage.setAttribute('aria-describedby', childTitle.id);
      manage.addEventListener('click', () => openChildManagement(child, manage));
      head.append(manage);
      const row=node('div',undefined,'family-actions');row.append(button('Chọn gói học',()=>full(()=>manageChild(child,'/nang-cap/'))));card.append(row);view.append(card);window.LearningJourney?.mountParent(card,child,context);
    }
    const footer = node('div', undefined, 'family-actions family-overview-actions');
    const capacity=state().childCapacity,add=button('Thêm con', () => full(() => addChild(false)));
    add.dataset.familyAddChild='';
    if(capacity){
      const count=node('p',capacity.used>capacity.limit?'Đã tạo '+capacity.used+' hồ sơ con · Giới hạn tạo: '+capacity.limit:'Hồ sơ con: '+capacity.used+'/'+capacity.limit,'family-help');
      count.dataset.childCapacitySummary='';footer.append(count);
      add.disabled=!capacity.canAdd;
      if(capacity.remaining===0)add.title='Tài khoản đã đạt giới hạn '+capacity.limit+' hồ sơ con.';
    }
    footer.append(add);const firstCard=view.querySelector('.family-child-card');view.insertBefore(footer,firstCard||null);
    applyGameUsage(batch, result.gameUsage, result.overview?.map(child => child.gameUsage));
  }
  function canManageChild({childId, context}) {
    return currentPage === 'parent' && protectedPage && canReadGameUsage(context) && ownsGameUsageChild(childId);
  }
  function isOpenManagement(panel) {
    return childManagement === panel && panel.dialog.open && canManageChild(panel);
  }
  function closeChildManagement(restoreFocus = true) {
    if (!childManagement) return;
    const {dialog, opener, read} = childManagement;
    childManagement = null;
    read?.abort();
    dialog.close();
    dialog.remove();
    if (restoreFocus && opener.isConnected) opener.focus({preventScroll: true});
  }
  function openChildManagement(child, opener) {
    const childId = String(child.id), context = state().context;
    if (busy || childManagement || !/^[1-9]\d*$/.test(childId) || !canManageChild({childId, context})) return;
    status();
    const dialog = node('dialog', undefined, 'family-child-management');
    const title = node('h2', 'Quản lý ' + (child.nickname || child.name));
    title.id = 'family-child-management-title';
    title.tabIndex = -1;
    dialog.setAttribute('aria-labelledby', title.id);
    const heading = node('h3', 'Giới hạn lượt chơi mỗi ngày');
    const instructions = node('p', 'Giới hạn mỗi trò tính chung lượt chơi với AI và với bạn. Để trống là không giới hạn. Nhập 0 để ngừng mở lượt chơi mới.', 'family-help');
    instructions.id = 'family-child-management-help';
    dialog.setAttribute('aria-describedby', instructions.id);
    const feedback = node('p', undefined, 'family-help family-management-feedback');
    feedback.setAttribute('role', 'status');
    const error = node('p', undefined, 'family-status family-management-feedback');
    error.setAttribute('role', 'alert');
    error.dataset.error = 'true';
    const settings = node('form', undefined, 'family-form');
    const fields = node('fieldset', undefined, 'family-management-fields');
    const legend = node('legend', 'Lượt chơi tối đa mỗi ngày', 'family-management-legend');
    const controls = node('div', undefined, 'family-actions family-management-actions');
    const cancel = node('button', 'Hủy', 'secondary');
    cancel.type = 'button';
    const retry = node('button', 'Thử lại', 'secondary');
    retry.type = 'button';
    retry.hidden = true;
    const save = node('button', 'Lưu giới hạn');
    save.type = 'submit';
    save.hidden = true;
    fields.hidden = true;
    fields.append(legend);
    controls.append(cancel, retry, save);
    settings.append(fields, controls);
    dialog.append(title, heading, instructions, feedback, error, settings);
    const panel = {dialog, opener, childId, context, read: null, saving: false};
    childManagement = panel;

    function handleError(problem) {
      if (!isOpenManagement(panel)) return;
      if (problem.familyAccessChanged || problem.code === 'family_parent_pin_required' || problem.status === 401) {
        closeChildManagement(false);
        profiles.refresh().catch(() => {});
        return;
      }
      error.textContent = problem.message || 'Chưa thể kết nối. Vui lòng thử lại.';
    }
    async function load() {
      if (!isOpenManagement(panel) || panel.read) return;
      const read = new AbortController();
      panel.read = read;
      const focusRetry = document.activeElement === retry;
      if (focusRetry) title.focus({preventScroll: true});
      retry.hidden = true;
      error.textContent = '';
      feedback.textContent = 'Đang tải giới hạn lượt chơi…';
      try {
        const result = await profiles.request(`${gameLimitsAction}?childId=${childId}`, undefined, {signal: read.signal, expectedContext: context});
        if (!isOpenManagement(panel)) return;
        const max = result.maxLimit;
        const games = gameLimitIds.map(id => Array.isArray(result.games) && result.games.find(game => game?.id === id));
        if (String(result.childId) !== childId || !Number.isSafeInteger(max) || max < 1 || games.some(game => !game || typeof game.label !== 'string' ||
          (game.limit !== null && (!Number.isSafeInteger(game.limit) || game.limit < 0 || game.limit > max)))) {
          throw new Error('Chưa thể đọc giới hạn của hồ sơ này. Vui lòng thử lại.');
        }
        for (const game of games) {
          const input = field(fields, game.label, game.id, 'number', {
            required: false, min: 0, max, step: 1, inputmode: 'numeric', placeholder: 'Không giới hạn'
          });
          input.value = game.limit ?? '';
          const label = input.parentElement.firstElementChild;
          label.id = 'family-child-game-' + game.id;
          input.setAttribute('aria-labelledby', label.id);
          if (Number.isSafeInteger(game.used) && game.used >= 0) {
            const usage = node('span', `Đã dùng ${game.used} lượt hôm nay`, 'family-help family-management-usage');
            usage.id = 'family-child-usage-' + game.id;
            input.parentElement.insertBefore(usage, input);
            input.setAttribute('aria-describedby', usage.id);
          }
        }
        fields.hidden = false;
        save.hidden = false;
        feedback.textContent = '';
      } catch (problem) {
        if (!isOpenManagement(panel)) return;
        feedback.textContent = '';
        handleError(problem);
        if (isOpenManagement(panel)) {
          retry.hidden = false;
          if (focusRetry) retry.focus();
        }
      } finally {
        panel.read = null;
      }
    }
    settings.addEventListener('submit', async event => {
      event.preventDefault();
      if (!isOpenManagement(panel) || panel.saving || fields.hidden || !settings.reportValidity()) return;
      const limits = Object.fromEntries(gameLimitIds.map(id => {
        const value = settings.elements.namedItem(id).value;
        return [id, value === '' ? null : Number(value)];
      }));
      panel.saving = fields.disabled = cancel.disabled = save.disabled = true;
      parentGameUsage?.read?.abort();
      error.textContent = '';
      feedback.textContent = 'Đang lưu giới hạn lượt chơi…';
      try {
        const result = await profiles.request(gameLimitsAction, {childId: child.id, limits}, {expectedContext: context});
        if (!isOpenManagement(panel)) return;
        if (String(result.childId) !== childId) throw new Error('Chưa thể xác nhận giới hạn đã lưu. Vui lòng thử lại.');
        const batch = parentGameUsage;
        const usageCard = batch?.cards.get(childId);
        const sameDay = usageCard && isCurrentGameUsage(batch) && batch.day === result.day && performance.now() < batch.deadline;
        const rendered = sameDay && renderGameUsage(usageCard, result.games);
        if (batch && !sameDay) expireGameUsage(batch);
        closeChildManagement();
        status('Đã lưu giới hạn lượt chơi cho ' + (child.nickname || child.name) + '.');
        if (!rendered) refreshParentGameUsage();
      } catch (problem) {
        handleError(problem);
      } finally {
        if (isOpenManagement(panel)) {
          panel.saving = fields.disabled = cancel.disabled = save.disabled = false;
          feedback.textContent = '';
          if (document.activeElement === document.body || document.activeElement === dialog) save.focus();
        }
      }
    });
    cancel.addEventListener('click', () => closeChildManagement());
    retry.addEventListener('click', load);
    dialog.addEventListener('cancel', event => {
      event.preventDefault();
      if (!panel.saving) closeChildManagement();
    });
    document.body.append(dialog);
    dialog.showModal();
    title.focus({preventScroll: true});
    load();
  }
  function navigate(target,update=true){if(state().onboarding?.needsPassword)return createPassword();const views={overview:parent,parent:parent,addchild:()=>addChild(false),devices:account,account,cart};if(!views[target])target='overview';if(target==='devices')target='account';if(update)history.replaceState(null,'','/gia-dinh/?view='+target);return full(views[target]);}
  function cart(){clear('cart',true);const section=node('div',undefined,'family-cart');view.append(section);return window.FamilyCart?.mount(section);}

  function displayDate(value){return value?new Date(value).toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh'}):'Chưa có';}
  async function loadRewards(section){
    const context=state().context;
    const active=()=>section.isConnected&&currentPage==='account'&&state().context===context&&profiles.profileOf().type==='parent';
    section.replaceChildren(node('h3','Giới thiệu & phần thưởng'),node('p','Đang tải gói thưởng…'));
    try{
      const data=await api('referrals');if(!active())return;
      section.replaceChildren(node('h3','Giới thiệu & phần thưởng'));
      section.append(node('p','Giới thiệu gia đình mới: khi họ mua VIP/VIP+ lần đầu, ba mẹ nhận 1 tháng cùng hạng. Gói câu hỏi/đề không áp dụng.'));
      const code=node('strong',data.code,'family-referral-code'),copyRow=node('div',undefined,'family-actions');
      const copy=async text=>{try{await navigator.clipboard.writeText(text);status('Đã sao chép.');}catch{status('Chưa sao chép tự động được. Ba mẹ chọn mã hoặc liên kết để sao chép.');}};
      const share=node('a','Liên kết giới thiệu');share.href=location.origin+'/gia-dinh/?mode=register&ref='+encodeURIComponent(data.code);
      copyRow.append(code,button('Sao chép mã',()=>copy(data.code),'secondary'),button('Sao chép liên kết',()=>copy(share.href),'secondary'));section.append(copyRow,share);
      if(data.referrerCode)section.append(node('p','Mã người giới thiệu: '+data.referrerCode,'family-help'));
      else if(data.eligible){const{f,submit}=form(async b=>{await api('referrals/attribute',{code:b.code});await loadRewards(section);status('Đã lưu mã người giới thiệu.');},'Lưu mã');field(f,'Mã người giới thiệu (nếu có)','code','text',{maxlength:12,autocomplete:'off'});f.append(submit);section.append(f);}
      const grid=node('div',undefined,'family-reward-list');
      if(!data.rewards.length)grid.append(node('p','Chưa có gói thưởng. Gói chưa dùng được giữ để ba mẹ áp dụng khi cần.','family-help'));
      for(const reward of data.rewards){
        const card=node('article',undefined,'family-reward-card');card.dataset.rewardId=String(reward.id);
        card.append(node('h4','1 tháng '+reward.tier),node('strong',({available:'Chưa dùng',applied:'Đã áp dụng',revoked:'Đã thu hồi'})[reward.status]),node('p','Nhận ngày '+displayDate(reward.granted_at),'family-help'));
        if(reward.student_id)card.append(node('p','Con nhận: '+reward.child_name),node('p',displayDate(reward.starts_at)+' → '+displayDate(reward.ends_at),'family-help'));
        if(reward.status==='revoked')card.append(node('p','Giao dịch nguồn đã được admin hủy/hoàn tiền.','family-help'));
        if(reward.status==='available'){
          const label=node('label','Chọn con nhận gói','family-field'),select=node('select');select.setAttribute('aria-label','Con nhận gói thưởng '+reward.id);const empty=node('option','Chọn một con');empty.value='';select.append(empty);
          for(const child of state().children||[]){const o=node('option',child.name||child.nickname);o.value=child.id;select.append(o);}label.append(select);
          const confirmation=node('div',undefined,'family-reward-confirmation');
          card.append(label,button('Xem trước áp dụng',async()=>{if(!select.value)throw Error('Ba mẹ chọn một con để nhận gói.');const childId=Number(select.value),p=await api('referrals/preview',{rewardId:reward.id,childId});if(!active())return;confirmation.replaceChildren(node('p','Áp dụng 1 tháng '+p.tier+' cho '+p.childName+'. Từ '+displayDate(p.startsAt)+' đến '+displayDate(p.endsAt)+'. Gói đang có được giữ, gói thưởng xếp sau thời hạn hiện có.'),button('Xác nhận áp dụng',async()=>{await api('referrals/apply',{rewardId:reward.id,childId,previewToken:p.previewToken});if(active()){await loadRewards(section);status('Đã áp dụng gói thưởng cho con.');}}),button('Hủy',()=>confirmation.replaceChildren(),'secondary'));}),confirmation);
          select.addEventListener('change',()=>confirmation.replaceChildren());
        }
        grid.append(card);
      }
      section.append(grid,node('h3','Thông báo tài khoản'));
      if(!data.notices.length)section.append(node('p','Chưa có thông báo.','family-help'));
      for(const n of data.notices){const row=node('article',undefined,'family-notice');row.dataset.read=String(Boolean(n.read_at));row.append(node('strong',n.title),node('p',n.body),node('small',displayDate(n.created_at)));section.append(row);}
      const unread=data.notices.filter(n=>!n.read_at).map(n=>n.id);if(unread.length)section.append(button('Đánh dấu đã đọc',async()=>{await api('referrals/read',{ids:unread});if(active())await loadRewards(section);},'secondary'));
      section.append(node('h3','Gói đã mua · Hủy / hoàn tiền'),node('p','Gửi yêu cầu để admin đối soát. Quyền học chỉ thay đổi sau khi admin xác nhận; chuyển trả tiền được xử lý riêng.','family-help'));
      for(const order of data.subscriptions){
        const row=node('article',undefined,'family-reward-card');row.dataset.paymentOrderId=String(order.id);row.append(node('strong',order.tier+' · '+order.child_name+' · '+(order.period==='year'?'12 tháng':'1 tháng')),node('p','Mã giao dịch: '+order.reference,'family-help'));if(order.id===data.firstSubscriptionOrderId)row.append(node('p','Gói VIP/VIP+ đầu tiên của tài khoản','family-help'));
        if(order.subscription_reversed_at)row.append(node('p','Đã rollback ngày '+displayDate(order.subscription_reversed_at)));
        else if(order.request_id)row.append(node('p',order.resolved_at?'Đã xử lý yêu cầu':'Yêu cầu đang chờ admin xử lý'));
        else{const area=node('div');row.append(button('Yêu cầu hủy / hoàn tiền',()=>{const{f,submit}=form(async b=>{await api('subscription-requests',{orderId:order.id,kind:b.kind,message:b.message});if(active()){await loadRewards(section);status('Đã gửi yêu cầu. Gói học chưa thay đổi.');}},'Gửi yêu cầu');const label=node('label','Loại yêu cầu','family-field'),choice=node('select');choice.name='kind';for(const [value,text]of [['cancel','Hủy gói'],['refund','Hoàn tiền']]){const o=node('option',text);o.value=value;choice.append(o);}label.append(choice);f.append(label);field(f,'Lý do / nội dung yêu cầu','message','text',{minlength:3,maxlength:2000});f.append(submit);area.replaceChildren(f,button('Đóng',()=>area.replaceChildren(),'secondary'));},'secondary'),area);}
        section.append(row);
      }
    }catch(error){if(active()){section.replaceChildren(node('h3','Giới thiệu & phần thưởng'),node('p',error.message));section.append(button('Tải lại phần thưởng',()=>loadRewards(section),'secondary'));}}
  }

  async function account(){
    clear('account',true);title('Tài khoản phụ huynh','Quản lý thông tin đăng nhập và quyền truy cập của gia đình.');
    const identity=node('section',undefined,'family-layout-account-identity');
    const identityHead=node('div',undefined,'family-layout-account-head');identityHead.append(profiles.avatar({type:'parent'}),node('h3','Tài khoản phụ huynh'));identity.append(identityHead);
    if(state().family?.email)identity.append(node('p',state().family.email,'family-account-email'));
    identity.append(button('Đổi mật khẩu',()=>full(passwordForm),'secondary'));view.append(identity);
    const rewardSection=node('section',undefined,'family-rewards');view.append(rewardSection);loadRewards(rewardSection);
    const section=node('section',undefined,'family-account-devices'),heading=node('h3','Thiết bị đăng nhập'),list=node('div');
    heading.id='family-devices-title';section.setAttribute('aria-labelledby',heading.id);list.setAttribute('aria-live','polite');list.append(node('p','Đang đọc các thiết bị…','family-help'));
    section.append(heading,list);view.append(section);
    const all=node('div',undefined,'family-actions');all.append(button('Đăng xuất tất cả thiết bị',()=>full(logoutAllPrompt),'danger'));section.append(all);
    view.append(node('hr',undefined,'family-divider'));actions(button('Xóa tài khoản',()=>full(deleteAccount),'danger'));
    const result=await api('devices');
    if(!section.isConnected&&!suspended?.fragment.contains(section))return;
    list.replaceChildren();
    const dates=new Intl.DateTimeFormat('vi-VN',{hour:'2-digit',minute:'2-digit',day:'2-digit',month:'2-digit',year:'numeric',timeZone:'Asia/Ho_Chi_Minh'});
    for(const device of result.devices||[]){
      const row=node('section',undefined,'family-device'),own=String(device.id)===String(state().device?.id);
      row.classList.toggle('is-current',own);
      const info=node('div',undefined,'family-device-info'),name=node('strong',device.name||'Thiết bị · Trình duyệt');
      info.append(name);
      if(own)info.append(node('span','Máy đang dùng','family-device-current'));
      const seen=new Date(device.lastSeenAt||''),activity=node('p','Hoạt động gần nhất: ','family-help');
      if(Number.isNaN(seen.getTime()))activity.append('Chưa có thông tin');
      else{const time=node('time',dates.format(seen));time.dateTime=seen.toISOString();activity.append(time);}
      info.append(activity);
      row.append(info,button(own?'Đăng xuất':'Thu hồi',()=>full(async()=>{await api('devices/revoke',{deviceId:device.id});if(own){profiles.accept({authenticated:false});login();}else await account();}),'secondary'));
      row.querySelector('button').setAttribute('aria-label',(own?'Đăng xuất máy này: ':'Thu hồi thiết bị: ')+(device.name||'Thiết bị'));
      list.append(row);
    }
    if(!list.childNodes.length)list.append(node('p','Chưa có thiết bị để hiển thị.','family-help'));
  }
  function deleteAccount(){clear('delete-account',true);title('Xóa tài khoản gia đình','Đóng tài khoản sẽ đăng xuất mọi thiết bị và ngừng quyền truy cập của gia đình. Chứng từ giao dịch được giữ theo yêu cầu lưu trữ; thao tác này không xóa ngay mọi bản ghi.');const {f,submit}=form(async data=>{if(data.confirm!=='on')throw new Error('Ba mẹ cần xác nhận đóng tài khoản.');await api('account/delete',{password:data.password,confirm:'XOA TAI KHOAN'});f.reset();profiles.accept({authenticated:false});login();status('Tài khoản đã đóng. Các thiết bị đã được đăng xuất.');},'Xác nhận xóa tài khoản');field(f,'Mật khẩu 5BMath','password','password',{maxlength:128,autocomplete:'current-password'});check(f,'Tôi xác nhận đóng tài khoản gia đình và ngừng quyền truy cập của các hồ sơ con.','confirm',true);submit.className='danger';f.append(submit);view.append(f);actions(button('Giữ tài khoản',account,'secondary'));}
  function forgotPassword(){clear('forgot');authBrand();title('Lấy lại mật khẩu','Nhập email của ba mẹ để nhận liên kết xác nhận và tự đặt mật khẩu mới.');const {f,submit}=form(async data=>{await api('password/reset/request',{email:data.email});f.reset();status('Vui lòng kiểm tra hộp thư.');},'Gửi liên kết xác nhận');authField(f,'Email của ba mẹ','email','email',{autocomplete:'email',maxlength:254});f.append(submit);view.append(f);const back=node('div',undefined,'family-auth-back');back.append(link('Về đăng nhập','/gia-dinh/'));view.append(back);}
  function resetPassword(){clear('reset');authBrand();title('Đặt mật khẩu mới','Đặt mật khẩu mới để mở Góc Phụ Huynh.');if(!resetToken){view.append(node('p','Liên kết thiếu mã xác nhận. Ba mẹ vui lòng yêu cầu liên kết mới.'));actions(button('Lấy liên kết mới',()=>{leaveReset('/gia-dinh/?mode=forgot');forgotPassword();}));return;}const {f,submit}=form(async data=>{if(data.password!==data.confirm)throw new Error('Hai lần nhập mật khẩu chưa khớp.');await api('password/reset/confirm',{token:resetToken,newPassword:data.password,confirmPassword:data.confirm});f.reset();leaveReset('/gia-dinh/?view=parent');return home();},'Xác nhận mật khẩu mới');authField(f,'Mật khẩu mới (từ 6 ký tự)','password','password',{minlength:6,maxlength:128,autocomplete:'new-password'});authField(f,'Nhập lại mật khẩu mới','confirm','password',{minlength:6,maxlength:128,autocomplete:'new-password'});authPasswordToggles(f);f.append(submit);view.append(f);const back=node('div',undefined,'family-auth-back');back.append(button('Về đăng nhập',()=>{leaveReset('/gia-dinh/');login();},'family-text-button'),button('Lấy liên kết mới',()=>{leaveReset('/gia-dinh/?mode=forgot');forgotPassword();},'family-text-button'));view.append(back);}

    async function manageChild(child,destination){await api('parent/select',{childId:child.id});const next=new URLSearchParams(location.search).get('next');location.assign(safePath(next,destination));}
  function addChild(first=false){
    if(state().onboarding?.needsPassword)return createPassword();
    if(state().device?.childOnly){
      clear('add-child');title('Thêm hồ sơ con','Ba mẹ mở Góc Phụ Huynh trên thiết bị được phép quản lý gia đình.');return;
    }
    const capacity=state().childCapacity;
    if(capacity?.remaining===0){
      clear('add-child',true);title('Đã đủ '+capacity.limit+' hồ sơ con','Mỗi tài khoản chỉ được tạo tối đa '+capacity.limit+' hồ sơ con.');
      actions(button('Về Góc Phụ Huynh',()=>full(parent),'secondary'));return;
    }
    if(capacity?.canAdd===false)return full(()=>addChild(first));
    clear('add-child',!first);document.body.classList.toggle('family-first-child',first);title(first?'Tạo hồ sơ con':'Thêm hồ sơ con');
    const {f,submit}=form(async data=>{
      let result;
      try{result=await api('children/add',{name:data.nickname,grade:Number(data.grade),requestKey:data.requestKey});}
      catch(error){if(error.code==='family_child_limit_reached'){await profiles.refresh();addChild(first);return;}throw error;}
      const childId=result.addedChildId;
      if(first){await api('select',{childId});f.reset();location.assign('/tai-khoan/');}
      else{f.reset();await parent();status('Đã thêm hồ sơ con.');}
    },'Tạo hồ sơ con');
    field(f,'Tên con','nickname','text',{maxlength:40,autocomplete:'off'});
    const gradeLabel=node('label',undefined,'family-field'),grade=node('select');grade.name='grade';grade.required=true;
    const placeholder=node('option','Chọn khối lớp');placeholder.value='';placeholder.disabled=true;placeholder.selected=true;grade.append(placeholder);
    for(let value=1;value<=5;value++){const option=node('option','Lớp '+value);option.value=String(value);grade.append(option);}
    gradeLabel.append(node('span','Khối lớp của con'),grade);f.append(gradeLabel);
    f.append(submit);view.append(f);
  }
  function passwordForm(){clear('password',true);title('Đổi mật khẩu 5BMath','Mật khẩu từ 6 ký tự, dùng để đăng nhập.');const {f,submit}=form(async data=>{if(data.password!==data.confirm)throw new Error('Hai lần nhập mật khẩu chưa khớp.');await api('password',{newPassword:data.password,confirmPassword:data.confirm});f.reset();await navigate('account');status('Đã đổi mật khẩu.');},'Lưu mật khẩu');field(f,'Mật khẩu mới','password','password',{minlength:6,maxlength:128,autocomplete:'new-password'});field(f,'Nhập lại mật khẩu mới','confirm','password',{minlength:6,maxlength:128,autocomplete:'new-password'});authPasswordToggles(f);f.append(submit);view.append(f);actions(button('Quay lại',()=>navigate('account'),'secondary'));}
  function logoutAllPrompt(){clear('logout-all',true);title('Đăng xuất tất cả thiết bị?','Các máy của ba mẹ và các con đều cần đăng nhập lại. Tiến độ học vẫn được giữ.');actions(button('Đăng xuất tất cả',()=>full(async()=>{await api('devices/logout-all',{});profiles.accept({authenticated:false});login();status('Đã đăng xuất tất cả thiết bị.');}),'danger'),button('Giữ đăng nhập',()=>full(account),'secondary'));}
  async function logout(){await api('logout',{});suspended=null;profiles.accept({authenticated:false});login();}
  function safePath(value,fallback){if(typeof value!=='string'||!/^\/(?!\/)/.test(value)||/[\\\u0000-\u0020\u007f]/.test(value))return fallback;try{const target=new URL(value,location.origin);return target.origin===location.origin?target.pathname+target.search+target.hash:fallback;}catch{return fallback;}}
  async function restoreParent(){
    if(suspended?.page==='parent'){
      suspended=null;
      return run(parent);
    }
    if(suspended){view.replaceChildren(suspended.fragment);protectedPage=true;currentPage=suspended.page;syncShellView();const focus=suspended.focus;suspended=null;status();if(focus?.isConnected)focus.focus({preventScroll:true});if(currentPage==='cart')await window.FamilyCart?.resume();return;}
    return navigate(new URLSearchParams(location.search).get('view')==='cart'?'cart':'parent',false);
  }
  function retainCart(){
    if(state().device?.childOnly||profiles.profileOf().type!=='parent')return false;
    if(currentPage==='cart-locked'){
      profiles.open({target:'parent',stay:true,onSuccess:restoreParent});
      return true;
    }
    return currentPage==='cart'&&protectedPage&&state().scope==='parent_full'&&!state().parentLocked;
  }
  window.addEventListener('family-privilege-expired',()=>{closeChildManagement(false);if(!protectedPage)return;const fragment=document.createDocumentFragment(),focus=document.activeElement,page=currentPage;while(view.firstChild)fragment.append(view.firstChild);suspended={fragment,focus,page};lockedShell(page);profiles.open({target:'parent',stay:true,onSuccess:restoreParent});});
  window.addEventListener('family-access-invalidated',()=>{closeChildManagement(false);clearParentGameUsage();window.FamilyCart?.unmount();suspended=null;view.replaceChildren();currentPage='';protectedPage=false;status('Hồ sơ hoặc phiên vừa thay đổi.');actions(button('Mở lại gia đình',async()=>{await profiles.refresh();await home();},'secondary'));});
  window.addEventListener('family-guest',()=>{window.FamilyCart?.unmount();suspended=null;login();status('Phiên đã hết hạn. Ba mẹ vui lòng đăng nhập lại.',true);});
  window.addEventListener('focus',refreshParentGameUsage);
  document.addEventListener('visibilitychange',refreshParentGameUsage);
  window.addEventListener('online',refreshParentGameUsage);
  window.addEventListener('hashchange',()=>{if(new URLSearchParams(location.hash.slice(1)).has('token')||currentPage==='reset'){history.replaceState(null,'','/gia-dinh/?mode=reset'+location.hash);if(busy){location.reload();return;}resetToken=resetTokenFromLocation();run(home);}});
  window.addEventListener('pageshow',event=>{if(event.persisted)refreshParentGameUsage();});
  window.addEventListener('pagehide',()=>{
    closeChildManagement(false);
    if (!parentGameUsage) return;
    parentGameUsage.read?.abort();
    expireGameUsage(parentGameUsage);
  });
  setInterval(refreshParentGameUsage,60000);
  window.FamilyApp={navigate:target=>run(()=>navigate(target)),retainCart};
  window.addEventListener('family-state-updated',()=>{
    if(childManagement&&!canManageChild(childManagement))closeChildManagement(false);
    const batch = parentGameUsage;
    if (batch && !isCurrentGameUsage(batch)) clearParentGameUsage();
    else if (batch) {
      for (const [id, card] of batch.cards) {
        if (ownsGameUsageChild(id)) continue;
        renderGameUsage(card, null);
        card.region.hidden = true;
      }
    }
    document.body.classList.toggle('family-authenticated',Boolean(state().authenticated));const trial=document.querySelector('[data-family-guest-trial]');if(trial)trial.hidden=Boolean(state().authenticated);
  });
  run(async()=>{await profiles.init();await home();});
})();
