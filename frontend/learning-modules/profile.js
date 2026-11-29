/* profile: extracted behavior; state and cross-feature services supplied explicitly. */
(function(global){'use strict';
function create(ctx){
function showEvolution(pet){
        if(!Object.hasOwn(ctx.evolutionRows,pet))return;
        const title=ctx.mascotAvatars[pet][0],steps=ctx.mascotVisuals.rankSteps;
        ctx.host.showModal(`<section class="pet-evolution"><p class="eyebrow">Hành trình trưởng thành</p><h2 class="modal-title">Tiến hóa của ${ctx.escape(title)}</h2><p>Mười chặng đường, mỗi chặng có ba bậc. Em giữ toàn bộ kinh nghiệm khi đổi Bạn Đồng Hành.</p><div class="pet-evolution-grid">${steps.filter(step=>step.sub===0).map((step,i)=>`<article class="pet-evolution-form">${ctx.mascotVisuals.portrait(pet,step.threshold,title+' · '+step.name)}<div><h3>${ctx.escape(step.name)} I–III</h3><strong>Từ ${step.threshold} kinh nghiệm</strong><ul>${steps.slice(i*3,i*3+3).map(s=>`<li><span>${ctx.escape(s.name)} ${['I','II','III'][s.sub]}</span><b>${s.threshold} XP</b></li>`).join('')}</ul></div></article>`).join('')}</div><p class="learning-notice">Thần Mộc III là bậc cao nhất. Em vẫn tích lũy kinh nghiệm sau mốc này.</p><div class="pet-evolution-preview"><h3>Bản mẫu bảy dạng tiếp theo</h3><p>Các dạng từ Cây Non đến Thần Mộc.</p><img loading="lazy" src="/arena-art/evolution-preview/${ctx.escape(ctx.mascotVisuals.data[pet].id)}.webp" alt="Bảy mẫu tạo hình tiếp theo của ${ctx.escape(title)}" style="display:block;width:100%;height:auto;border-radius:16px"></div></section>`);
    }

function accountPagination(kind,record){
        const pages=Math.max(1,Math.ceil(record.total/5)),label='thông báo';
        return record.total?`<nav class="account-pagination" aria-label="Trang ${label}"><span>${record.total} ${label} · Trang ${record.page} / ${pages}</span><div class="actions"><button type="button" class="btn outline" data-account-page="${kind}" data-page="${record.page-1}" ${record.page<=1||record.loading?'disabled':''}>Trang trước</button><button type="button" class="btn outline" data-account-page="${kind}" data-page="${record.page+1}" ${record.page>=pages||record.loading?'disabled':''}>Trang sau</button></div></nav>`:'';
    }

function accountRecordsMarkup(kind){
        if(kind!=='notifications')return '';
        const record=ctx.accountPages[kind],rows=record.rows||[];
        const title='Thông báo tài khoản';
        let body;
        if(kind==='notifications')body=rows.map(item=>`<article class="account-notification ${item.read_at?'is-read':'is-unread'}" data-notification-row="${Number(item.id)}"><div class="account-notification-copy"><div class="account-notification-state">${item.read_at?'Đã đọc':'Chưa đọc'}<time datetime="${ctx.escape(item.created_at)}">${ctx.escape(ctx.accountDate(item.created_at))}</time></div><h3>${ctx.escape(ctx.notificationTitle(item))}</h3><p class="account-notification-sender"><span>Người gửi</span><strong>${ctx.escape(ctx.notificationSender(item))}</strong></p></div><button class="btn ${item.read_at?'outline':'dark'}" type="button" data-notification="${Number(item.id)}" aria-label="Xem thông báo: ${ctx.escape(ctx.notificationTitle(item))}" ${ctx.notificationPending===item.id?'disabled':''}>${ctx.notificationPending===item.id?'Đang mở…':'Xem'}</button></article>`).join('');
        const empty='Em chưa có thông báo.';
        return `<div class="account-records-head"><h2 data-account-heading tabindex="-1">${title}</h2>${kind==='notifications'?`<span class="account-record-count">${ctx.unreadNotificationCount()} chưa đọc</span>`:''}</div><div class="account-records-list">${body||`<p class="account-records-empty">${empty}</p>`}</div><p class="account-records-feedback" id="${kind}-feedback" role="alert" ${record.error?'':'hidden'}>${ctx.escape(record.error)}</p>${record.loading?'<p class="account-records-loading" role="status">Đang tải…</p>':''}${accountPagination(kind,record)}`;
    }

function accountRecordsSection(kind){if(kind!=='notifications')return '';return `<section class="card card-pad account-records" id="account-${kind}" aria-label="Thông báo tài khoản">${accountRecordsMarkup(kind)}</section>`;}

async function loadAccountPage(kind,page=ctx.accountPages[kind].page,{quiet=false}={}){
        if(!ctx.live||!PlatformAPI.snapshot.authenticated)return;
        if(PlatformAPI.familyContext){Object.assign(ctx.accountPages[kind],{rows:[],total:0,loading:false,error:''});ctx.updateAccountSection(kind);return;}
        const record=ctx.accountPages[kind],owner=ctx.accountPageOwner,ticket=++record.request;
        record.loading=!quiet;record.error='';if(!quiet)ctx.updateAccountSection(kind);
        try{
            let result=await PlatformAPI.request(kind+'?page='+Math.max(1,page));
            const last=Math.max(1,Math.ceil(result.total/5));
            if(result.page>last)result=await PlatformAPI.request(kind+'?page='+last);
            if(owner!==ctx.accountPageOwner||ticket!==record.request)return;
            Object.assign(record,{page:result.page,rows:result.rows,total:result.total,error:''});
            if(kind==='notifications')ctx.adoptNotificationSummary(result);
        }catch(error){if(owner===ctx.accountPageOwner&&ticket===record.request){record.error='Chưa tải được '+'thông báo'+'. '+error.message;}}
        finally{if(owner===ctx.accountPageOwner&&ticket===record.request){record.loading=false;ctx.updateAccountSection(kind);}}
    }

async function readNotification(control){
        if(ctx.notificationPending!==null)return;
        const identity=Number(control.dataset.notification),owner=ctx.accountPageOwner,lifecycle=ctx.notificationLifecycle;
        const selected=ctx.accountPages.notifications.rows?.find(item=>item.id===identity);
        ctx.notificationPending=identity;ctx.notificationVersion++;control.disabled=true;control.textContent='Đang mở…';
        try{
            const result=await PlatformAPI.request('notifications/'+identity+'/read',{});
            if(owner!==ctx.accountPageOwner)return;
            ctx.syncAccountPages(result);ctx.updateUnreadBadge();
            const detail=result.notification||selected;
            await loadAccountPage('notifications',ctx.accountPages.notifications.page,{quiet:true});
            if(ctx.currentRoute!=='profile'||lifecycle!==ctx.notificationLifecycle||!detail)return;
            const dialog=document.querySelector('#modal'),oldLabel=dialog.getAttribute('aria-labelledby');
            ctx.host.showModal(`<article class="account-notification-detail"><p class="account-detail-kicker">Thông báo tài khoản</p><h2 class="modal-title" id="account-notification-title">${ctx.escape(ctx.notificationTitle(detail))}</h2><dl class="notification-detail-meta"><div><dt>Người gửi</dt><dd>${ctx.escape(ctx.notificationSender(detail))}</dd></div><div><dt>Ngày gửi</dt><dd>${ctx.escape(ctx.accountDate(detail.created_at))}</dd></div></dl><div class="notification-detail-body">${ctx.escape(detail.body||'')}</div><div class="actions"><button class="btn dark" type="button" id="close-notification-detail">Đóng thông báo</button></div></article>`);
            dialog.setAttribute('aria-labelledby','account-notification-title');
            document.querySelector('#close-notification-detail').onclick=()=>dialog.close();
            dialog.addEventListener('close',()=>{if(oldLabel===null)dialog.removeAttribute('aria-labelledby');else dialog.setAttribute('aria-labelledby',oldLabel);const next=document.querySelector(`[data-notification="${identity}"]`)||document.querySelector('#account-notifications [data-account-heading]');next?.focus({preventScroll:true});},{once:true});
            document.querySelector('#close-notification-detail').focus();
        }catch(error){
            ctx.accountPages.notifications.error='Chưa mở được thông báo. '+error.message;ctx.updateAccountSection('notifications');ctx.host.toast(error.message);
        }finally{ctx.notificationPending=null;const next=document.querySelector(`[data-notification="${identity}"]`);if(next){next.disabled=false;next.textContent='Xem';}ctx.scheduleNotificationPolling();}
    }

function personalNoticeContext(){
        const owner=PlatformAPI.snapshot.account?.id;
        if(ctx.personalNotices.owner!==owner)ctx.personalNotices={owner,rows:null,total:0,unreadCount:0,error:'',pending:null};
        return ctx.personalNotices;
    }

function personalRewardNotices(){return '';}

function personalNotificationsPanel(){
        const context=personalNoticeContext();
        return `<section class="card card-pad account-records" id="account-notifications" aria-label="Thông báo của em"><h2>Thông báo của em</h2><p>${personalCount(context.unreadCount)} chưa đọc</p>${context.error?`<p role="alert">${ctx.escape(context.error)}</p>`:''}${context.rows===null?'<p role="status">Đang tải thông báo…</p>':context.rows.length?context.rows.map(item=>`<article class="account-notification ${item.readAt?'is-read':'is-unread'}"><div><h3>${ctx.escape(item.title||'Thông báo')}</h3><p>${ctx.escape(item.senderName||'5BMath')} · ${ctx.escape(ctx.accountDate(item.createdAt))}</p><small>${item.readAt?'Đã đọc':'Chưa đọc'}</small></div><button type="button" class="btn outline" data-personal-notice="${Number(item.id)}">Xem</button></article>`).join(''):'<p>Em chưa có thông báo lớp học.</p>'}</section>`;
    }

function updatePersonalNotices(){
        const node=document.querySelector('#account-notifications');if(!node)return;
        node.outerHTML=personalNotificationsPanel();
        document.querySelectorAll('[data-personal-notice]').forEach(button=>button.onclick=()=>readPersonalNotice(button));
    }

async function loadPersonalNotices(){
        if(!ctx.live||ctx.currentRoute!=='profile'||!ctx.learnerBackgroundAllowed())return;
        const context=personalNoticeContext();if(context.pending)return context.pending;
        context.pending=(async()=>{
            try{const result=await PlatformAPI.request('personal/notifications');
                if(context!==ctx.personalNotices||context.owner!==PlatformAPI.snapshot.account?.id||ctx.currentRoute!=='profile'||!ctx.learnerBackgroundAllowed())return;
                Object.assign(context,{rows:result.rows||[],total:result.total||0,unreadCount:result.unreadCount||0,error:''});
            }catch(error){if(context===ctx.personalNotices)context.error='Chưa tải được thông báo. '+error.message;}
            finally{context.pending=null;if(context===ctx.personalNotices&&context.owner===PlatformAPI.snapshot.account?.id&&ctx.currentRoute==='profile')updatePersonalNotices();}
        })();return context.pending;
    }

async function readPersonalNotice(button){
        const context=personalNoticeContext(),id=Number(button.dataset.personalNotice);if(button.disabled||!ctx.learnerBackgroundAllowed())return;
        button.disabled=true;
        try{const result=await PlatformAPI.request('personal/notifications/read',{ids:[id]});
            if(context!==ctx.personalNotices||context.owner!==PlatformAPI.snapshot.account?.id||ctx.currentRoute!=='profile'||!ctx.learnerBackgroundAllowed())return;
            const detail=(result.rows||[]).find(item=>Number(item.id)===id);Object.assign(context,{rows:result.rows||[],total:result.total||0,unreadCount:result.unreadCount||0,error:''});updatePersonalNotices();
            if(detail){ctx.host.showModal(`<article><h2 class="modal-title">${ctx.escape(detail.title||'Thông báo')}</h2><p>${ctx.escape(detail.senderName||'5BMath')} · ${ctx.escape(ctx.accountDate(detail.createdAt))}</p><p class="notification-detail-body">${ctx.escape(detail.body||'')}</p><button type="button" class="btn outline" id="personal-notice-close">Đóng</button></article>`);document.querySelector('#personal-notice-close').onclick=()=>document.querySelector('#modal')?.close();}
        }catch(error){if(context===ctx.personalNotices){context.error='Chưa mở được thông báo. '+error.message;updatePersonalNotices();}}
        finally{if(button.isConnected)button.disabled=false;}
    }

function personalCount(value){return Number.isInteger(Number(value))&&Number(value)>=0?ctx.content.format(Number(value)):'—';}

function personalContinue(){
        const item=PlatformAPI.snapshot.personalSummary?.continueStudy;
        if(!item)return '<section class="personal-study-next"><h3>Hành trình học</h3><p>Chưa có bài đang học dở. Em có thể chọn một bài mới.</p>'+ctx.link('Chọn bài giảng','weekly','outline')+'</section>';
        const title=item.kind==='retake'?'Làm lại đề':'Học tiếp';
        return '<section class="personal-study-next"><h3>'+title+'</h3><p>'+ctx.escape(item.title||'Bài học của em')+'</p>'+(item.kind==='retake'?ctx.button('Làm lại đề','continue-study','dark'):('<a class="btn dark" href="'+safeStudyHref(item.href)+'">Học tiếp</a>'))+'</section>';
    }

function safeStudyHref(value){return typeof value==='string'&&/^\/(?!\/)/.test(value)&&!/[\\\s]/.test(value)?ctx.escape(value):ctx.href('weekly');}

async function continueStudy(){
        const item=PlatformAPI.snapshot.personalSummary?.continueStudy;if(!item)return;
        if(item.kind!=='retake'){location.assign(item.href);return;}
        if(item.provider==='pilot'&&typeof LocalPilot!=='undefined'&&LocalPilot.retakeOwned)return LocalPilot.retakeOwned(item.examId);
        const result=await PlatformAPI.request('exams/'+encodeURIComponent(item.examId)+'/retake',{requestKey:ctx.uid()});
        location.assign(ctx.href('testing',{id:result.exam.id}));
    }

function personalSummaryCard(){
        const summary=PlatformAPI.snapshot.personalSummary||{},study=summary.study||{};
        return `<section class="card card-pad personal-overview"><div class="personal-identity">${ctx.art(ctx.state.mascot,ctx.petName())}<div><span class="tag sage" data-account-membership>${ctx.escape(ctx.member())}</span><h2>${ctx.escape(ctx.name())}</h2><p>Khối ${ctx.grade()}${ctx.state.birthYear?' · Sinh năm '+ctx.escape(ctx.state.birthYear):''}</p><p>${ctx.escape(ctx.petName())} · ${ctx.content.format(ctx.state.points)} XP</p></div></div><div class="actions">${ctx.button('Đổi tên','rename','outline')}${companionRemaining()>0?ctx.button('Đổi Bạn Đồng Hành','open-companion','outline'):''}</div><p class="personal-companion-note">${companionRemaining()>0?'Còn '+companionRemaining()+' lượt đổi Bạn Đồng Hành.':'Đã dùng lượt chọn lại Bạn Đồng Hành.'}</p><dl class="personal-summary" aria-label="Tổng kết học tập"><div><dt>Bài đã học</dt><dd>${personalCount(study.completedLessons)}</dd></div><div><dt>Bài luyện đã nộp</dt><dd>${personalCount(study.submittedExams)}</dd></div><div><dt>Câu đã trả lời</dt><dd>${personalCount(study.answeredQuestions)}</dd></div></dl>${personalContinue()}${!summary.study?'<p class="learning-notice">Tổng kết đang chờ dữ liệu từ máy chủ.</p>':''}</section>`;
    }

function personalInvitePanel(){return '';}

async function loadBossDecorations(owner,csrf,familyContext){
 const panel=document.querySelector('[data-boss-decorations]');if(!panel||!ctx.live)return;
 const same=()=>panel.isConnected&&PlatformAPI.snapshot.account?.id===owner&&PlatformAPI.snapshot.csrf===csrf&&PlatformAPI.familyContext===familyContext;
 async function request(body){
  const path=body===undefined?'boss/decorations':'boss/decorations/select';
  return PlatformAPI.request(path,body,{owner,expectedCsrf:csrf,expectedFamilyContext:familyContext});
 }
 function draw(result){
  if(!same())return;
  const now=Number(result.serverTime)||Date.now();
  const identity=document.querySelector('.personal-identity');
  identity?.querySelector('[data-selected-boss]')?.remove();
  const selected=(result.items||[]).find(item=>item.selected&&item.active);
  if(identity&&selected){
   const decoration=document.createElement('span');decoration.className='boss-decor-selected';decoration.dataset.selectedBoss='';
   decoration.innerHTML=`<img src="/arena-art/boss-decor/${Number(selected.imageIndex)}.webp" alt=""><strong>${ctx.escape(selected.title)}</strong>`;
   identity.append(decoration);
  }
  panel.innerHTML=`<h2>Huy hiệu Boss của em</h2><p>Hạ boss cùng các bạn để mở huy hiệu và danh hiệu trong 7 ngày.</p><div class="boss-decor-grid">${(result.items||[]).map(item=>{
   const left=Math.max(0,Math.ceil((Number(item.expiresAt)-now)/3600000));
   const when=item.active?`Còn ${Math.floor(left/24)} ngày ${left%24} giờ`:item.expiresAt?'Đã hết hạn':'Chưa nhận';
   return `<article class="boss-decor-item ${item.active?'':'is-locked'}"><img src="/arena-art/boss-decor/${Number(item.imageIndex)}.webp" alt=""><h3>${ctx.escape(item.boss)}</h3><p>${ctx.escape(item.title)}</p><small>${when}</small>${item.active?`<button type="button" class="btn ${item.selected?'dark':'outline'}" data-boss-select="${Number(item.imageIndex)}">${item.selected?'Đang trang trí':'Chọn trang trí'}</button>`:''}</article>`;
  }).join('')}</div><p data-boss-decor-status role="status"></p>`;
  panel.querySelectorAll('[data-boss-select]').forEach(button=>button.onclick=async()=>{
   const item=result.items[Number(button.dataset.bossSelect)];button.disabled=true;
   try{draw(await request({boss:item.selected?null:item.boss}));}
   catch(error){if(same()){panel.querySelector('[data-boss-decor-status]').textContent=error.message;button.disabled=false;}}
  });
 }
 try{draw(await request());}catch(error){if(same())panel.textContent='Chưa tải được huy hiệu Boss. Em hãy thử lại sau.';}
}
function bossDecorationsPanel(){
 if(!ctx.live)return '';
 const owner=PlatformAPI.snapshot.account?.id,csrf=PlatformAPI.snapshot.csrf,familyContext=PlatformAPI.familyContext;
 setTimeout(()=>loadBossDecorations(owner,csrf,familyContext),0);
 return '<section class="card card-pad boss-decorations" data-boss-decorations aria-label="Huy hiệu Boss"><p>Đang tải huy hiệu…</p></section>';
}
function liveProfile() {
        setTimeout(()=>window.FamilyCart?.mountMemberCredits(document.querySelector('[data-personal-credits]')),0);
        return ctx.intro('Cá nhân','Một góc riêng cho hành trình học của em.')+personalSummaryCard()+'<section class="card card-pad member-credits" data-personal-credits aria-label="Số dư câu và đề"></section>'+bossDecorationsPanel()+'<section class="card card-pad journey-personal-card" data-journey-personal><div class="journey-personal-heading"><h2>Kiểm tra của em</h2><span data-journey-count hidden></span></div><div data-journey-feed><p>Đang kiểm tra đề mới và kết quả…</p></div><a class="btn dark" href="/kiem-tra-ca-nhan/">Mở kiểm tra cá nhân</a></section>'+personalNotificationsPanel()+ctx.themeSettings();
    }

function openCompanionDialog(){
        if(!companionRemaining())return;
        ctx.host.showModal(ctx.views.mascot());
        document.querySelectorAll('#modal-body [data-learning^="choose-"]').forEach(node=>node.onclick=async()=>{
            try{const pet=node.dataset.learning.slice(7);await chooseCompanion(pet);if(ctx.state.mascot===pet)document.querySelector('#modal')?.close();}
            catch(error){ctx.host.toast(error.message);}
        });
        document.querySelectorAll('#modal-body [data-evolution]').forEach(node=>node.onclick=()=>showEvolution(node.dataset.evolution));
    }

function initials() {
        return ctx.name().trim().split(/\s+/).slice(-2).map(part => part[0]).join('').toLocaleUpperCase('vi');
    }

function companionRemaining(){
        const value=ctx.live?PlatformAPI.snapshot.account?.companionChangesRemaining??PlatformAPI.snapshot.state?.companionChangesRemaining:ctx.state.companionChangesRemaining??1;
        return Number.isInteger(Number(value))&&Number(value)>=0?Number(value):0;
    }

async function chooseCompanion(pet){
        if(ctx.companionChanging||pet===ctx.state.mascot)return;
        if(!companionRemaining()){ctx.host.toast('Em đã dùng lượt chọn lại Bạn Đồng Hành.');return;}
        if(ctx.browser&&!window.confirm('Dùng 1 lượt đổi Bạn Đồng Hành. Chọn '+ctx.mascotAvatars[pet][0]+'?'))return;
        ctx.companionChanging=true;
        if(ctx.browser)document.querySelectorAll('[data-learning^="choose-"]').forEach(node=>node.disabled=true);
        try{if(ctx.live)await ctx.mutate('mascot',{mascot:pet});else{ctx.state.mascot=pet;ctx.state.companionChangesRemaining=0;ctx.save();}}
        finally{ctx.companionChanging=false;ctx.refresh();}
    }
const views = {
mascot() {
            return `<section class="personal-companion" aria-labelledby="companion-heading"><h2 id="companion-heading">Bạn Đồng Hành</h2><p>${companionRemaining()>0?'Em còn '+companionRemaining()+' lượt đổi Bạn Đồng Hành. Lượt được cộng dồn, không hết hạn.':'Em đã dùng lượt chọn lại Bạn Đồng Hành.'} Kinh nghiệm và quyền học được giữ nguyên.</p>
            <section class="card feature-row sage mascot-feature"><div>${ctx.badge('Đang đồng hành · '+ctx.petRank(ctx.level()),'white')}<h2>${ctx.escape(ctx.petName())}</h2><p>${ctx.content.format(ctx.state.points)} kinh nghiệm · Cùng khám phá mười chặng trưởng thành</p>${ctx.meter(ctx.rankPercent(),'Tiến độ huy hiệu')}<small>${ctx.rankProgress()}</small></div>${ctx.art(ctx.state.mascot,ctx.petName())}</section>
            ${ctx.heading('Chọn lại Bạn Đồng Hành')}<div class="grid2">${['dog','horse','dolphin','octopus','starfish','bee','butterfly','ca-map','tiger','crab','eagle','sparrow','sprout','cu-meo','fox','voi','rabbit','cat','gau','lion'].map(pet => {const title=ctx.mascotAvatars[pet][0];return `<section class="card card-pad pet-option">${ctx.art(pet,title)}<div><h3>${title}</h3>${pet === ctx.state.mascot ? ctx.badge('Đang chọn','sage') : companionRemaining()>0?ctx.button('Chọn ' + title,'choose-' + pet,'outline'):'<span class="tag">Đã hết lượt đổi</span>'}<button type="button" class="btn outline pet-evolution-button" data-evolution="${pet}" aria-label="Xem tiến hóa của ${title}">Xem tiến hóa</button></div></section>`;}).join('')}</div></section>`;
        },
profile() {
            if(ctx.live)return liveProfile();
            return ctx.intro('Cá nhân','Hồ sơ trải nghiệm trên trình duyệt.')+`<section class="card card-pad personal-overview"><div class="personal-identity">${ctx.art(ctx.state.mascot,ctx.petName())}<div><h2>${ctx.escape(ctx.name())}</h2><p>${ctx.escape(ctx.petName())}</p></div></div><div class="actions">${ctx.button('Đổi tên','rename','outline')}${companionRemaining()>0?ctx.button('Đổi Bạn Đồng Hành','open-companion','outline'):''}</div><p>Kết nối máy chủ để xem tổng kết học tập của em.</p></section>`+ctx.themeSettings();
        }
};
const actions = {
'continue-study':continueStudy,
'open-companion':openCompanionDialog,
'choose-sparrow':()=>chooseCompanion('sparrow'),
'choose-butterfly':()=>chooseCompanion('butterfly'),
'choose-dolphin':()=>chooseCompanion('dolphin'),
'choose-cu-meo':()=>chooseCompanion('cu-meo'),
'choose-sprout':()=>chooseCompanion('sprout'),
'choose-voi':()=>chooseCompanion('voi'),
'choose-lion':()=>chooseCompanion('lion'),
'choose-starfish':()=>chooseCompanion('starfish'),
'choose-fox':()=>chooseCompanion('fox'),
'choose-tiger':()=>chooseCompanion('tiger'),
'choose-eagle':()=>chooseCompanion('eagle'),
'choose-ca-map':()=>chooseCompanion('ca-map'),
'choose-bee':()=>chooseCompanion('bee'),
'choose-octopus':()=>chooseCompanion('octopus'),
'choose-rabbit':()=>chooseCompanion('rabbit'),
'choose-crab':()=>chooseCompanion('crab'),
'choose-gau':()=>chooseCompanion('gau'),
'choose-cat':()=>chooseCompanion('cat'),
'choose-dog':()=>chooseCompanion('dog'),
'choose-horse':()=>chooseCompanion('horse'),
'refresh-account':async () => {ctx.applySnapshot(await PlatformAPI.refresh());ctx.refresh();},
rename() {
            ctx.host.showModal(`<h2 class="modal-title">Đổi biệt danh</h2><form id="learning-name-form"><label class="field"><span>Biệt danh của em</span><input name="name" value="${ctx.escape(ctx.name())}" minlength="2" maxlength="40" autocomplete="nickname" aria-describedby="nickname-help nickname-error" required></label><p class="modal-copy" id="nickname-help">${ctx.escape(ctx.nicknames.help)}</p><p id="nickname-error" role="alert"></p><button class="btn dark" type="submit">Lưu tên</button></form>`);
            const nameInput = document.querySelector('#learning-name-form [name=name]');
            nameInput.oninput = () => {nameInput.removeAttribute('aria-invalid');document.querySelector('#nickname-error').textContent='';};
            document.querySelector('#learning-name-form').onsubmit = async event => {
                event.preventDefault();
                const error = ctx.nicknames.error(nameInput.value);
                if (error) {document.querySelector('#nickname-error').textContent=error;nameInput.setAttribute('aria-invalid','true');nameInput.focus();return;}
                const value = ctx.nicknames.normalize(nameInput.value);
                if(ctx.live){
                    try{await ctx.mutate('profile',{name:value});document.querySelector('#modal').close();ctx.refresh();}
                    catch(error){document.querySelector('#nickname-error').textContent=error.message;}
                    return;
                }
                ctx.host.progress.name = value;
                ctx.host.saveProgress();
                document.querySelector('#modal').close();
                ctx.refresh();
            };
        }
};
return {views,actions,showEvolution,accountPagination,accountRecordsMarkup,accountRecordsSection,loadAccountPage,readNotification,personalNoticeContext,personalRewardNotices,personalNotificationsPanel,updatePersonalNotices,loadPersonalNotices,readPersonalNotice,personalCount,personalContinue,safeStudyHref,continueStudy,personalSummaryCard,personalInvitePanel,liveProfile,openCompanionDialog,initials,companionRemaining,chooseCompanion};
}
const api={create};(global.LearningFeatures??={})['profile']=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
