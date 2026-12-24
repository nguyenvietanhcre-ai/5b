/* commerce: extracted behavior; state and cross-feature services supplied explicitly. */
(function(global){'use strict';
function create(ctx){
function svipPlan(registration=false) {
        const features=['🌱 Không giới hạn chức năng trên 5bmath.vn','👩‍🏫 Lớp sĩ số nhỏ, giáo viên sát sao','💬 Review từng học sinh sau mỗi buổi học','📝 Mini test mỗi buổi học','🏆 Big test mỗi tháng'];
        return `<section class="card card-pad plan gold">${ctx.badge('👑 SVip','gold')}<h2>${registration?'Học Zoom online':'SVip / Học Zoom online'}</h2><strong class="plan-price">${registration?'Học phí: 100k/buổi':'100k/Buổi'}</strong><ul>${features.map(text=>`<li class="plan-highlight">${text}</li>`).join('')}</ul><p class="free-highlight"><mark>MIỄN PHÍ</mark> 1 buổi trao đổi 1-1 với giáo viên mỗi tháng</p>${registration?'<div class="actions"><a class="btn dark" href="dang-ky-kiem-tra-dau-vao/">Đăng ký kiểm tra đầu vào</a><a class="btn outline" href="https://zalo.me/0984763971" target="_blank" rel="noopener noreferrer">Đăng ký tư vấn · Zalo</a><a class="btn outline" href="https://www.facebook.com/5bmath" target="_blank" rel="noopener noreferrer">Đăng ký tư vấn · Facebook</a></div>':'<a class="btn dark" href="https://zalo.me/0984763971" target="_blank" rel="noopener noreferrer">Đăng ký tư vấn</a>'}</section>`;
    }

function upgradeView(beneficiary,account) {
        const period=ctx.query('period')==='year'?'year':'month',year=period==='year';
        const parent=Boolean(beneficiary),membership=account?.membership??ctx.member();
        const target=parent?{childId:beneficiary.id}:{};
        const trial=account?.signupTrial||account?.signupBenefit||(ctx.live?(PlatformAPI.snapshot.account?.signupTrial||PlatformAPI.snapshot.account?.signupBenefit):null);
        function purchaseButtons(plan){
            if(plan==='Free')return membership===plan?'<span class="tag sage">Gói hiện tại</span>':'<span class="tag">Miễn phí</span>';
            if(membership==='SVip')return '<span class="tag sage">Đã có quyền qua lớp Zoom</span>';
            if(membership==='VIP+'&&plan==='VIP'&&!trial)return '<span class="tag">Đã bao gồm trong VIP+</span>';
            const renewal=membership===plan&&!trial;
            const buy='<a class="btn dark" data-plan-buy href="'+ctx.escape(ctx.href('payment',{...target,plan,period}))+'">'+(parent?'Mua ngay':renewal?'Gia hạn '+plan:'Chọn '+plan+' →')+'</a>';
            const add=parent?FamilyCart.planButton({studentId:beneficiary.id,plan,period}):'';
            return (renewal?'<span class="tag sage">Gói hiện tại</span>':'')+(add?'<div class="plan-purchase-actions">'+buy+add+'</div>':buy);
        }
        const groups=[
          {key:'foundation',title:'Học nền tảng',features:[
            {key:'sgk-lessons',label:'Bài giảng miễn phí SGK',values:['Có','Có','Có']},
            {key:'sgk-practice',label:'Luyện tập cơ bản SGK',values:['Có','Có','Có']},
            {key:'garden-games',label:'Trò chơi Vườn Tranh Tài',values:['Có','Có','Có']}
          ]},
          {key:'advanced',title:'Học nâng cao',features:[
            {key:'advanced-videos',label:'Series video nâng cao',values:['Không','Có','Có']},
            {key:'three-step-solutions',label:'Bài giải chi tiết 3 bước',values:['Không','Có','Có']},
            {key:'learning-plan',label:'Bản đồ kỹ năng & kế hoạch ôn',values:['Không','Có','Có']}
          ]},
          {key:'allowances',title:'Câu hỏi, đề & linh vật',features:[
            {key:'advanced-questions',label:'Câu Nâng cao',values:['0','100 câu/tháng','100 câu/tháng']},
            {key:'thinking-questions',label:'Câu Tư duy HSG',values:['0','0','10 câu/tháng']},
            {key:'general-exams',label:'Đề chung',values:['0','4 đề/tháng','4 đề/tháng']},
            {key:'school-exams',label:'Đề theo trường · Lớp 5',values:['0','0','4 đề/tháng']},
            {key:'mascot-unlocks',label:'Lượt mở khóa linh vật',values:['0',(year?'10':'1')+' lượt',(year?'20':'2')+' lượt']}
          ]}
        ];
        const plans=[
          {name:'Free',price:'0đ',style:'bronze',eyebrow:'Khởi đầu miễn phí',copy:'Học nền tảng mỗi ngày'},
          {name:'VIP',price:year?'1.000.000đ':'100.000đ',style:'silver',eyebrow:'Học và luyện nâng cao',copy:'Luyện đều, hiểu chắc'},
          {name:'VIP+',price:year?'2.000.000đ':'200.000đ',style:'gold vip-plus',eyebrow:'Thêm Tư duy · Đề theo trường',copy:'Chinh phục mục tiêu cao hơn'}
        ];
        function featureMarkup(feature, index){
            const value=feature.values[index], unavailable=value==='Không'||value==='0';
            const boolean=value==='Có'||value==='Không';
            const display=boolean?(value==='Có'?'✓':'—'):'<span'+(feature.key==='mascot-unlocks'&&index>0?' data-plan-unlocks':'')+'>'+value+'</span>';
            return '<li class="plan-feature'+(unavailable?' plan-feature-unavailable':'')+'" data-plan-feature="'+feature.key+'"><span class="plan-feature-label">'+feature.label+'</span><strong class="plan-feature-value"'+(boolean?' aria-label="'+value+'"':'')+'>'+display+'</strong></li>';
        }
        const featureTracks=groups.reduce((count,group)=>count+group.features.length+1,0);
        plans.forEach((plan,index)=>{
            const available=[], inherited=[], excluded=[];
            for(const group of groups)for(const feature of group.features){
                const value=feature.values[index];
                const row=featureMarkup(feature,index);
                if(value==='Không'||value==='0')excluded.push(row);
                else if(index>0&&feature.values[index-1]===value)inherited.push(row);
                else available.push(row);
            }
            const disclosure=(rows,label)=>rows.length?'<details class="plan-feature-details"><summary>'+label+'</summary><ul>'+rows.join('')+'</ul></details>':'';
            plan.features='<ul class="plan-highlight-list">'+(index?'<li class="plan-inherits"><span aria-hidden="true">✓</span> Toàn bộ quyền lợi '+plans[index-1].name+'</li>':'')+available.join('')+(index===0?'<li class="plan-inherits"><span aria-hidden="true">✓</span> Đề sưu tầm · Lời giải tóm tắt</li>':'')+'</ul>'+disclosure(inherited,'Xem quyền lợi '+(index?plans[index-1].name:''))+disclosure(excluded,'Quyền lợi chưa có');
        });
        const comparison='<div class="grid3 plans subscription-plans" style="--plan-feature-tracks:'+featureTracks+';--plan-track-count:'+(featureTracks+3)+'">'+plans.map(p=>
          '<section class="card card-pad plan '+p.style+'" data-plan-name="'+p.name+'"'+(p.name==='Free'?'':' data-subscription-plan="'+p.name+'" data-period="'+period+'"')+'>'+
          '<header class="plan-heading" data-plan-region="header"><span class="layout-plan-icon">'+ctx.tile(p.name==='Free'?'leaf':p.name==='VIP'?'spark':'zap')+'</span><p class="plan-eyebrow">'+p.eyebrow+'</p><h2>'+p.name+'</h2><p class="plan-copy">'+p.copy+'</p><p class="plan-price" data-plan-price>'+p.price+(p.name==='Free'?'':'<small>/'+(year?'năm':'tháng')+'</small>')+'</p></header>'+
          '<div class="plan-feature-list compact-plan-features" data-plan-region="features">'+p.features+'</div>'+
          '<div class="plan-footnote" data-plan-region="footnote">'+(p.name==='Free'?'':'<p class="billing-period-note" data-plan-year-note'+(year?'':' hidden')+'>Gói năm cấp câu và đề từng tháng; lượt mở khóa linh vật nhận một lần khi mua.</p>')+'</div>'+
          '<div class="plan-actions" data-plan-region="actions">'+purchaseButtons(p.name)+'</div></section>').join('')+'</div>';
        const addons=parent?FamilyCart.planCatalog(beneficiary.id):'<section class="student-pack-catalog" data-student-packs><p role="status">Chọn tab để xem các gói câu hỏi và đề.</p></section>';
        return (parent?'':ctx.intro('Gói học',''))+'<div class="package-store" data-package-store><div class="package-tabs segmented-control" role="tablist" aria-label="Loại gói"><button type="button" role="tab" id="package-tab-plans" aria-controls="package-panel-plans" data-package-tab="plans" aria-selected="true">Gói học</button><button type="button" role="tab" id="package-tab-packs" aria-controls="package-panel-packs" data-package-tab="packs" aria-selected="false" tabindex="-1">Gói câu hỏi/đề riêng</button></div><section id="package-panel-plans" role="tabpanel" aria-labelledby="package-tab-plans" data-package-panel="plans"><div class="plan-period-controls">'+billingSelector(period,'')+'</div>'+comparison+'<section class="card card-pad membership-policy-note"><h2>Chọn gói theo hành trình của con</h2><p><strong>Lớp 1–2:</strong> Luyện đều, xem lời giải và nuôi dưỡng hứng thú học.</p><p><strong>Lớp 3–4:</strong> Xây nền nâng cao, theo dõi kỹ năng.</p><p><strong>Lớp 5:</strong> Luyện theo Chuyên đề; làm đề tổng hợp; luyện đề riêng theo trường mục tiêu; câu Nâng Cao và Tư Duy phục vụ thi C2 CLC và HSG.</p></section>'+ '</section><section id="package-panel-packs" role="tabpanel" aria-labelledby="package-tab-packs" data-package-panel="packs" hidden>'+addons+'</section></div><div class="svip-standalone" data-svip-standalone>'+svipPlan(true)+'</div>';

    }

function billingSelector(period,plan){
        return '<div class="billing-period-selector segmented-control" role="group" aria-label="Kỳ đăng ký '+plan+'">'+[['month','Theo tháng'],['year','Theo năm']].map(([key,label])=>'<button type="button" class="btn '+(period===key?'dark':'outline')+'" data-billing-period="'+key+'" aria-pressed="'+(period===key)+'">'+label+'</button>').join('')+'</div>';
    }

function mountBillingPeriods(host){
        if(!host)return;
        if(host.billingPeriodHandler)host.removeEventListener('click',host.billingPeriodHandler);
        async function openPackage(key){
            const selected=host.querySelector('[data-package-tab="'+key+'"]');if(!selected)return;
            host.querySelectorAll('[data-package-tab]').forEach(tab=>{const active=tab.dataset.packageTab===key;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;});
            host.querySelectorAll('[data-package-panel]').forEach(panel=>panel.hidden=panel.dataset.packagePanel!==key);
            const packs=host.querySelector('[data-student-packs]');if(key!=='packs'||!packs||packs.dataset.loaded)return;packs.dataset.loaded='loading';
            const owner=PlatformAPI.snapshot.account?.id,context=PlatformAPI.familyContext;
            try{const data=await PlatformAPI.request('purchased-credits');if(!packs.isConnected||owner!==PlatformAPI.snapshot.account?.id||context!==PlatformAPI.familyContext)return;
              const allowed=['advanced-100','thinking-10','general-exams-10','school-exams-5'];
              packs.innerHTML='<div class="standalone-pack-grid">'+data.products.filter(p=>allowed.includes(p.sku)).map(p=>'<article class="card card-pad standalone-pack"><span class="tile">'+ctx.icon(p.unit==='questions'?'book':'file')+'</span><h2>'+ctx.escape(p.title)+'</h2><p class="pack-quantity">'+p.quantity+' '+(p.unit==='questions'?'câu':'đề')+'</p><strong class="pack-price">'+new Intl.NumberFormat('vi-VN').format(p.amount)+'đ</strong><p>Lượt mua không hết hạn</p><a class="btn dark" href="/gia-dinh/?view=cart">Nhờ ba mẹ mua gói</a></article>').join('')+'</div>';packs.dataset.loaded='true';
            }catch(error){packs.removeAttribute('data-loaded');packs.innerHTML='<p role="status">Chưa tải được các gói. '+ctx.escape(error.message)+'</p><button type="button" class="btn outline" data-package-tab="packs">Thử lại</button>';}
        }
        if(host.packageKeyHandler)host.removeEventListener('keydown',host.packageKeyHandler);
        host.packageKeyHandler=event=>{const tab=event.target.closest('[data-package-tab]');if(!tab||!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const key=event.key==='Home'?'plans':event.key==='End'?'packs':tab.dataset.packageTab==='plans'?'packs':'plans';openPackage(key);host.querySelector('[role="tab"][data-package-tab="'+key+'"]').focus();};
        host.addEventListener('keydown',host.packageKeyHandler);
        host.billingPeriodHandler=event=>{
            const tab=event.target.closest('[data-package-tab]');if(tab){void openPackage(tab.dataset.packageTab);return;}
            const button=event.target.closest('[data-billing-period]');
            if(!button||!host.contains(button)||host.querySelector('[data-add-family-cart]:disabled:not([data-plan-cart-loading])'))return;
            const period=button.dataset.billingPeriod,selected=button.closest('[data-subscription-plan]');
            if(!['month','year'].includes(period))return;
            const cards=selected?[selected]:[...host.querySelectorAll('[data-subscription-plan]')];
            const year=period==='year';
            for(const card of cards){
                const plan=card.dataset.subscriptionPlan;if(!['VIP','VIP+'].includes(plan))continue;
                card.dataset.period=period;
                const price=plan==='VIP'?(year?'1.000.000đ':'100.000đ'):(year?'2.000.000đ':'200.000đ');
                card.querySelector('[data-plan-price]').innerHTML=price+'<small>/'+(year?'năm':'tháng')+'</small>';
                card.querySelector('[data-plan-year-note]').hidden=!year;
                card.querySelector('[data-plan-unlocks]').textContent=String((year?10:1)*(plan==='VIP+'?2:1))+' lượt';
                const add=card.querySelector('[data-add-family-cart]');
                if(add){add.dataset.period=period;add.setAttribute('aria-label','Thêm vào giỏ · '+plan+' · '+(year?'12 tháng':'1 tháng'));}
                const buy=card.querySelector('[data-plan-buy]');
                if(buy){const url=new URL(buy.href);url.searchParams.set('period',period);buy.href=url.pathname+url.search;}
                const status=card.querySelector('[data-plan-cart-status]');if(status)status.textContent='';
            }
            (selected||button.parentElement).querySelectorAll('[data-billing-period]').forEach(control=>{
                const active=control.dataset.billingPeriod===period;
                control.setAttribute('aria-pressed',String(active));control.classList.toggle('dark',active);control.classList.toggle('outline',!active);
            });
            if(!selected){const url=new URL(location.href);url.searchParams.set('period',period);history.replaceState(history.state,'',url);}
        };
        host.addEventListener('click',host.billingPeriodHandler);
    }

function planChildSummary(child,account){
        const {membership}=account;
        const expiry=membership==='VIP+'?account.vipPlusExpiresAt:membership==='VIP'?account.vipExpiresAt:null;
        const quota=membership==='Free'?[['content','Ôn theo nội dung'],['combined','Đề tổng hợp']].map(([key,label])=>{
            const allowance=account.usage?.[key];
            return Number.isInteger(allowance?.limit)&&Number.isInteger(allowance.used)?`<p>${label} còn <strong>${Math.max(0,allowance.limit-allowance.used)}</strong> lượt hôm nay</p>`:'';
        }).join(''):'';
        return `<section class="card card-pad" data-plan-child-summary data-student-id="${ctx.escape(child.id)}"><h2>${ctx.escape(child.nickname||child.name)} · Lớp ${ctx.escape(child.grade)}</h2><p>Gói hiện tại <strong data-plan-membership>${membership==='SVip'?'SVip · Lớp Zoom':ctx.escape(membership)}</strong></p>${Date.parse(expiry)>Date.now()?`<p>Có hiệu lực đến <time datetime="${ctx.escape(expiry)}">${ctx.escape(ctx.accountDate(expiry))}</time></p>`:''}${quota}</section>`;
    }

function mountParentPlans(){
        const app=document.getElementById('learning-app'),picker=app?.querySelector('#parent-plan-picker');
        const panel=app?.querySelector('[data-parent-plan-details]');
        if(!picker||!panel)return;
        const profiles=window.FamilyProfiles;
        const entry=app.querySelector('[data-family-cart-link]');
        const familyId=profiles.state.family?.id;
        let controller,context,beneficiaryId;
        const sameParent=family=>family.authenticated&&family.activeProfile?.type==='parent'&&family.scope==='parent_full'&&!family.device?.childOnly&&family.family?.id===familyId;
        function clear(message){
            controller?.abort();controller=null;context=null;beneficiaryId=null;
            panel.removeAttribute('aria-busy');
            panel.hidden=!message;panel.replaceChildren();
            if(message){const status=document.createElement('p');status.setAttribute('role','status');status.textContent=message;panel.append(status);}
        }
        function onLoading(child){
            ctx.stopPaymentWatch();
            const dialog=document.getElementById('modal');
            if(dialog?.open&&dialog.querySelector('.checkout-review,.tuition-detail,.payment-order'))dialog.close();
            clear('Đang tải gói học…');

            panel.setAttribute('aria-busy','true');
        }
        function onError(child,error){
            if(!panel.isConnected||!sameParent(profiles.state))return;
            clear('Chưa tải được gói học của '+(child.nickname||child.name)+'. '+(error.message||'Ba mẹ vui lòng thử lại.'));
            const retry=document.createElement('button');retry.className='btn outline';retry.type='button';retry.dataset.planRetry='';retry.textContent='Thử lại';
            retry.onclick=()=>choose(child.id);panel.append(retry);
            if(error.code==='family_parent_pin_required')profiles.refresh().catch(()=>{});
        }
        async function load(family,initialSnapshot){
            const child=family.children?.find(profile=>String(profile.id)===String(family.selectedChildId));
            if(!child||!sameParent(family)||!family.context)return;
            const pending=context=family.context;
            beneficiaryId=String(child.id);
            const request=new AbortController();controller=request;
            const active=()=>panel.isConnected&&controller===request&&sameParent(profiles.state)&&profiles.state.context===pending&&String(profiles.state.selectedChildId)===String(child.id);
            try{
                const snapshot=await (initialSnapshot||PlatformAPI.request('session?view=plans',undefined,{signal:request.signal}));
                if(!active())return;
                const account=snapshot.account;
                if(!snapshot.authenticated||snapshot.csrf!==family.csrf||!['Free','VIP','VIP+','SVip'].includes(account?.membership))throw new Error('Thông tin gói chưa sẵn sàng.');
                const url=new URL(location.href);url.searchParams.set('childId',child.id);url.searchParams.delete('child');
                history.replaceState(history.state,'',url);
                panel.innerHTML=planChildSummary(child,account)+upgradeView(child,account);
                mountBillingPeriods(panel);
                panel.removeAttribute('aria-busy');
                // Subscription periods remain usable while optional cart/catalog data loads.
                const addButtons=[...panel.querySelectorAll('[data-add-family-cart]')];
                addButtons.forEach(button=>{button.disabled=true;button.dataset.planCartLoading='';});
                async function loadCart(){
                    if(!active())return;
                    const status=panel.querySelector('[data-catalog-status]');
                    if(status)status.textContent='Đang tải giỏ hàng và các gói bổ sung…';
                    try{
                        let controls;
                        const planData=await FamilyCart.loadPlanData(child.id,request.signal,quick=>{
                            if(!active())return;
                            controls=FamilyCart.mountPlans(app,{cart:quick.cart,catalog:{creditPacks:[],tuition:[],exams:[],balances:{}},context:pending});
                            addButtons.forEach(button=>{button.disabled=false;delete button.dataset.planCartLoading;});
                        });
                        if(!active())return;
                        addButtons.forEach(button=>{button.disabled=false;delete button.dataset.planCartLoading;});
                        if(controls)controls.updateCatalog(planData.catalog);else FamilyCart.mountPlans(app,{...planData,context:pending});
                        if(status)status.textContent='';
                    }catch(error){
                        if(!active())return;
                        if(status){status.textContent='Chưa tải được giỏ hàng. '+error.message+' ';const retry=document.createElement('button');retry.type='button';retry.className='btn outline';retry.textContent='Tải lại giỏ hàng';retry.onclick=loadCart;status.append(retry);}
                    }
                }
                loadCart();

            }catch(error){if(active())onError(child,error);}
        }
        const choose=ParentPlanPicker.mount(picker,{onLoading,onSelected:load,onError});
        function invalidate(){
            clear();
            if(entry)entry.textContent='Giỏ hàng';
        }
        function stateChanged(event){
            const family=event.detail?.state||profiles.state;
            if(!sameParent(family)||(context&&(family.context!==context||String(family.selectedChildId)!==beneficiaryId)))invalidate();
        }
        function openSelected(snapshot){
            const family=profiles.state;
            if(!sameParent(family))return invalidate();
            const requested=ctx.query('childId')||ctx.query('child');
            const child=family.children?.find(profile=>String(profile.id)===String(family.selectedChildId));
            if(requested&&requested!==String(child?.id)){
                const select=picker.querySelector('select');
                if(family.children?.some(profile=>String(profile.id)===requested)){select.value=requested;choose(requested);return;}
                return clear('Không tìm thấy hồ sơ con này. Ba mẹ chọn lại trong Mua cho ai.');
            }
            if(child){onLoading(child);load(family,snapshot?.csrf===family.csrf&&snapshot.account?.membership?snapshot:undefined);}
        }
        const restore=event=>{if(event.persisted)openSelected();};
        window.addEventListener('family-state-updated',stateChanged);
        window.addEventListener('family-access-invalidated',invalidate);
        window.addEventListener('pageshow',restore);
        ctx.unmountParentPlans=()=>{
            controller?.abort();controller=null;
            window.removeEventListener('family-state-updated',stateChanged);
            window.removeEventListener('family-access-invalidated',invalidate);
            window.removeEventListener('pageshow',restore);
        };
        openSelected(PlatformAPI.snapshot);
    }

function paymentMarkup(o) {
        const paid=o.status==='paid',cancelled=o.status==='cancelled',pending=o.status==='pending';
        const label=paid?'Đã hoàn thành':cancelled?'Đã hủy':'Chờ xác nhận thanh toán';
        const status=paid?(o.fee_id?'Học phí đã được ghi nhận thanh toán.':'Thanh toán thành công. Quyền học đã được ghi nhận cho tài khoản của em.'):cancelled?'Đơn này đã hủy. Em hãy liên hệ 5BMath để kiểm tra trước khi chuyển tiền.':o.automationEnabled?'Trang sẽ tự cập nhật khi giao dịch chuyển khoản được xác nhận.':'Quyền học được cập nhật sau khi 5BMath xác nhận khoản tiền đã nhận.';
        return `<div class="payment-order" data-payment-order="${Number(o.id)}" data-payment-status="${ctx.escape(o.status)}"><div class="payment-heading"><h3>${o.purchase_type==='exam'?ctx.escape(o.exam_title):o.fee_id?'Thanh toán học phí':'Nâng cấp '+ctx.escape(o.subscription_plan||'VIP')+' · '+(o.subscription_period==='year'?'1 năm · 12 tháng':Number(o.vip_months||1)+' tháng')}</h3>${ctx.badge(label,paid?'sage':'peach')}</div><dl class="payment-details"><div><dt>Số tiền</dt><dd><strong>${ctx.content.format(o.amount)}đ</strong></dd></div><div><dt>Đơn hàng</dt><dd><strong>Đơn #${Number(o.id)}</strong> · ${ctx.escape(o.reference)}</dd></div>${!o.fee_id&&o.purchase_type!=='exam'&&o.subscription_period==='year'?'<div><dt>Lượt học của gói năm</dt><dd>Cấp lượt từng chu kỳ tháng: VIP 100 câu Nâng cao + 4 đề chung; VIP+ thêm 10 câu Tư duy + 4 đề theo trường.</dd></div>'+((o.subscription_starts_at&&o.subscription_ends_at)?'<div><dt>Chu kỳ hạn mức câu</dt><dd>'+ctx.escape(ctx.accountDate(o.subscription_starts_at))+' → '+ctx.escape(ctx.accountDate(o.subscription_ends_at))+'</dd></div>':'<div><dt>Cấp quyền</dt><dd>Sau xác nhận thanh toán; lượt cấp từng tháng theo thời gian hiệu lực gói.</dd></div>'):''}${o.bankAccount?`<div><dt>Người nhận</dt><dd><strong>5BMath</strong></dd></div><div><dt>Tài khoản nhận</dt><dd>${ctx.escape(o.bank)} · ${ctx.escape(o.bankAccount)}</dd></div>`:''}</dl>${checkoutEvidenceMarkup(o)}${pending?(o.qrUrl?`<img class="payment-qr" src="${ctx.escape(String(o.qrUrl||'').replace('-compact2.png','-qr_only.png'))}" alt="QR chuyển khoản ${ctx.escape(o.reference)}" width="320" height="320"><p class="payment-transfer-note">Giữ nguyên số tiền và mã thanh toán khi chuyển khoản.</p>`:'<p class="learning-notice">Thông tin ngân hàng đang chờ cấu hình. Liên hệ 5BMath để được hướng dẫn thanh toán.</p>'):''}<p class="payment-confirmation ${paid?'is-paid':''}" role="status">${ctx.escape(status)}${paid&&o.paid_at?' Xác nhận lúc '+ctx.escape(ctx.accountDate(o.paid_at))+'.':''}</p><p class="payment-feedback" data-payment-feedback role="status" hidden></p><div class="actions payment-actions">${pending?'<button class="btn dark" type="button" data-payment-retry>Kiểm tra thanh toán</button>':''}<a class="btn outline" href="/lien-he/">Liên hệ hỗ trợ</a>${!o.fee_id?ctx.link('Chọn lại gói / kỳ','payment','outline'):''}${paid&&o.purchase_type==='exam'?'<button class="btn dark" type="button" data-open-purchased-exam>Mở đề đã mua</button>':''}${paid&&!o.fee_id?ctx.link('Xem tài khoản','profile','outline'):''}</div><p>Chọn lại không tự hủy đơn đang chờ. Nếu đã chuyển tiền, hãy liên hệ hỗ trợ trước khi tạo đơn khác.</p></div>`;
    }

function checkoutStyles(){
        if(document.querySelector('[data-checkout-styles]'))return;
        const sheet=document.createElement('link');sheet.rel='stylesheet';sheet.href=new URL('checkout-readiness.css',document.baseURI).href;sheet.dataset.checkoutStyles='true';document.head.append(sheet);
    }

function checkoutEvidenceMarkup(order){
        const s=order.checkoutSnapshot;
        if(!s)return '<p class="checkout-legacy">Đơn cũ: chưa lưu bằng chứng đồng ý theo phiên bản mới. Các thông tin giao dịch đã có vẫn được giữ.</p>';
        return `<details class="checkout-evidence"><summary>Thông tin đã xác nhận khi tạo đơn</summary><p><strong>${ctx.escape(s.title)}</strong> · ${ctx.escape(s.period==='year'?'12 tháng':s.period==='month'?'1 tháng':s.period)} · Tổng ${ctx.content.format(s.total)}đ</p><ul class="plan-feature-list">${(s.rights||[]).map(right=>'<li>'+ctx.escape(right)+'</li>').join('')}</ul><p>Người mua: ${ctx.escape(s.purchaser?.name)} · ${ctx.escape(s.purchaser?.contact)}<br>Vai trò tự khai: ${ctx.escape(({self:'Mua cho bản thân',parent:'Phụ huynh',representative:'Người đại diện'})[s.purchaser?.relationship]||'')}.</p><p>Đồng ý chính sách ${ctx.escape(s.acceptedPolicyVersion)} lúc ${ctx.escape(ctx.accountDate(s.acceptedAt))}. Thông tin người đại diện là tự khai.</p><a href="/phap-ly/">Xem bộ chính sách và phiên bản</a></details>`;
    }

function checkoutSummaryMarkup(p){
        return `<h3>${ctx.escape(p.title)}${p.type==='subscription'?' · '+(p.period==='year'?'12 tháng':'1 tháng'):''}</h3><p class="checkout-total">Tổng thanh toán: <strong>${ctx.content.format(p.total)}đ</strong></p><ul class="plan-feature-list">${p.rights.map(right=>'<li>'+ctx.escape(right)+'</li>').join('')}</ul><p>${ctx.escape(p.fulfillment)}</p>`;
    }

async function showCheckout(context){
        if(!ctx.paymentViewActive(context)||context.reviewRendered)return;
        checkoutStyles();context.reviewRendered=true;context.target.innerHTML='<p role="status">Đang đọc lựa chọn và giá từ máy chủ…</p>';
        try{
            const result=await PlatformAPI.request('payments/preview',context.body,{signal:context.controller.signal,owner:context.owner});
            if(!ctx.paymentViewActive(context))return;
            const p=result.preview;context.quoteHash=result.quoteHash;
            if(context.beneficiaryId&&String(p.studentId)!==context.beneficiaryId)throw new Error('Hồ sơ nhận gói đã thay đổi. Ba mẹ hãy chọn lại con.');
            context.target.innerHTML=`<form class="checkout-review"><h2>Xem lại trước khi tạo đơn</h2><p>Chưa tạo đơn và chưa cấp quyền. Bạn có thể sửa lựa chọn bên dưới.</p>${p.type==='subscription'?`<div class="checkout-selection"><label class="field"><span>Gói học</span><select name="plan"><option value="VIP" ${p.plan==='VIP'?'selected':''}>VIP</option><option value="VIP+" ${p.plan==='VIP+'?'selected':''}>VIP+</option></select></label><label class="field"><span>Kỳ thanh toán</span><select name="period"><option value="month" ${p.period==='month'?'selected':''}>1 tháng</option><option value="year" ${p.period==='year'?'selected':''}>12 tháng</option></select></label></div>`:''}<section class="checkout-summary" aria-live="polite">${checkoutSummaryMarkup(p)}</section><fieldset class="checkout-purchaser"><legend>Người mua và liên hệ</legend><label class="field"><span>Họ tên người mua</span><input name="purchaserName" autocomplete="name" maxlength="120" required></label><label class="field"><span>Email hoặc số điện thoại liên hệ</span><input name="purchaserContact" autocomplete="email" maxlength="200" required></label><label class="field"><span>Bạn mua với vai trò nào?</span><select name="relationship" required><option value="">Chọn vai trò</option><option value="self">Mua cho bản thân</option><option value="parent">Phụ huynh mua cho con</option><option value="representative">Người đại diện mua cho trẻ</option></select></label><label class="checkout-check" data-representative hidden><input type="checkbox" name="representativeDeclared"><span>Tôi tự khai là phụ huynh hoặc người đại diện mua thay trẻ. Thông tin này chưa được 5BMath xác minh.</span></label></fieldset><div class="checkout-policies"><p>Bộ chính sách bản nháp <strong>${ctx.escape(p.policyVersion)}</strong>. <a href="/dieu-khoan/" target="_blank" rel="noopener">Điều khoản</a> · <a href="/thanh-toan-va-cung-cap/" target="_blank" rel="noopener">Thanh toán và cung cấp</a> · <a href="/huy-va-hoan-tien/" target="_blank" rel="noopener">Hủy và hoàn tiền</a> · <a href="/bao-ve-du-lieu/" target="_blank" rel="noopener">Bảo vệ dữ liệu</a>.</p><label class="checkout-check"><input type="checkbox" name="accepted" required><span>Tôi đã xem lại lựa chọn, tổng tiền và đồng ý bộ chính sách phiên bản ${ctx.escape(p.policyVersion)} cho đơn này.</span></label></div><p data-checkout-error role="alert" hidden></p><div class="actions"><button class="btn dark" type="submit">Xác nhận và tạo đơn thanh toán</button><a class="btn outline" href="${ctx.href('upgrade')}">Xem lại các gói</a></div><p>Yêu cầu hủy hoặc hoàn tiền được hỗ trợ xét thủ công theo chính sách; gửi yêu cầu không tự động hoàn tiền hay thay đổi quyền học.</p></form>`;
            const form=context.target.querySelector('form'),error=form.querySelector('[data-checkout-error]'),submit=form.querySelector('[type="submit"]');
            form.elements.relationship.onchange=()=>{const other=form.elements.relationship.value!=='self'&&form.elements.relationship.value!=='';form.querySelector('[data-representative]').hidden=!other;form.elements.representativeDeclared.required=other;form.elements.representativeDeclared.checked=false;};
            const family=window.FamilyProfiles?.state;
            if(family?.activeProfile?.type==='parent'&&family.scope==='parent_full'){
                form.elements.purchaserContact.value=family.family?.email||'';
                form.elements.purchaserName.value=family.family?.parentName||'';
                form.elements.relationship.value='parent';
                form.elements.relationship.onchange();
            }
            let revision=0;
            const refresh=async()=>{
                if(!ctx.paymentViewActive(context))return;
                const generation=++revision;form.elements.accepted.checked=false;submit.disabled=true;context.quoteHash=null;error.hidden=true;
                context.body={plan:form.elements.plan.value,period:form.elements.period.value};
                try{const updated=await PlatformAPI.request('payments/preview',context.body,{signal:context.controller.signal,owner:context.owner});if(!ctx.paymentViewActive(context)||generation!==revision)return;context.quoteHash=updated.quoteHash;context.target.querySelector('.checkout-summary').innerHTML=checkoutSummaryMarkup(updated.preview);}
                catch(problem){if(ctx.paymentViewActive(context)&&generation===revision){error.textContent=problem.message;error.hidden=false;}}
                finally{if(ctx.paymentViewActive(context)&&generation===revision)submit.disabled=!context.quoteHash;}
            };
            if(p.type==='subscription'){form.elements.plan.onchange=refresh;form.elements.period.onchange=refresh;}
            form.onsubmit=async event=>{
                event.preventDefault();if(!context.quoteHash||!form.reportValidity()||context.busy)return;
                context.body={...context.body,checkout:{accepted:form.elements.accepted.checked,policyVersion:p.policyVersion,quoteHash:context.quoteHash,purchaser:{name:form.elements.purchaserName.value,contact:form.elements.purchaserContact.value,relationship:form.elements.relationship.value,representativeDeclared:form.elements.representativeDeclared.checked}}};
                await createPayment(context);if(ctx.paymentViewActive(context)&&context.order&&!context.dialog)loadPaymentHistory();
            };
        }catch(error){if(ctx.paymentViewActive(context)){context.reviewRendered=false;if(error.name!=='AbortError'){context.target.innerHTML=`<p role="alert">Chưa thể xem lại đơn. ${ctx.escape(error.message)}</p><button type="button" class="btn outline" data-review-retry>Thử lại</button>`;context.target.querySelector('[data-review-retry]').onclick=()=>showCheckout(context);}}}
    }

async function loadPaymentHistory(before=null){
        const target=document.querySelector('#payment-history'),owner=ctx.accountPageOwner;if(!target||!ctx.live)return;
        if(!before)target.innerHTML='<h2>Lịch sử đơn của tài khoản</h2><div data-order-history></div><p data-order-history-status role="status">Đang đọc lịch sử…</p>';
        const status=target.querySelector('[data-order-history-status]');
        try{const result=await PlatformAPI.request('payments'+(before?'?before='+before:''));if(!target.isConnected||owner!==ctx.accountPageOwner)return;status.textContent='';target.querySelector('[data-history-more]')?.remove();const list=target.querySelector('[data-order-history]');if(!before&&!result.orders.length)status.textContent='Tài khoản chưa có đơn thanh toán.';list.insertAdjacentHTML('beforeend',result.orders.map(o=>`<article class="checkout-history-row"><h3><a href="${ctx.href('payment',{order:o.id})}">Đơn #${Number(o.id)} · ${ctx.escape(o.reference)}</a></h3><p>${ctx.escape(o.exam_title||o.checkoutSnapshot?.title||o.subscription_plan||'Học phí')} · ${ctx.content.format(o.amount)}đ · ${ctx.escape(({pending:'Chờ thanh toán',paid:'Đã thanh toán',cancelled:'Đã hủy'})[o.status]||o.status)}</p><p>Tạo lúc ${ctx.escape(ctx.accountDate(o.created_at))}</p>${checkoutEvidenceMarkup(o)}<a class="btn outline" href="${ctx.href('payment',{order:o.id})}">Xem lại đơn</a></article>`).join(''));if(result.nextBefore){const more=document.createElement('button');more.type='button';more.className='btn outline';more.dataset.historyMore='true';more.textContent='Xem đơn cũ hơn';more.onclick=()=>{more.disabled=true;loadPaymentHistory(result.nextBefore);};target.append(more);}}
        catch(error){if(target.isConnected&&owner===ctx.accountPageOwner){status.textContent='Chưa đọc được lịch sử. '+error.message;const more=target.querySelector('[data-history-more]');if(more)more.disabled=false;}}
    }

function schedulePaymentCheck(context){
        clearTimeout(context.timer);context.timer=null;
        if(ctx.paymentAvailable(context)&&context.order?.status==='pending')context.timer=setTimeout(()=>checkPayment(context),Math.min(60000,15000*Math.max(1,context.failures)));
    }

function paymentFeedback(context,message,error=false){
        if(!ctx.paymentViewActive(context))return;
        const feedback=context.target.querySelector('[data-payment-feedback]');
        if(feedback){feedback.textContent=message;feedback.hidden=!message;feedback.classList.toggle('is-error',error);}
    }

function renderPaymentOrder(context,order){
        if(!ctx.paymentViewActive(context)||Number(order.account_id)!==Number(context.owner))return false;
        if(!['pending','paid','cancelled'].includes(order.status))throw new Error('Trạng thái đơn chưa hợp lệ. Em hãy thử lại.');
        context.order=order;
        if(!context.dialog&&typeof location!=='undefined'&&typeof history!=='undefined'){
            const address=new URL(location.href);
            if(address.searchParams.get('order')!==String(order.id)){address.searchParams.set('order',String(order.id));history.replaceState(null,'',address);}
            context.resumeOrderId=Number(order.id);
        }
        const markup=paymentMarkup(order);
        if(markup!==context.markup){
            const focused=context.target.querySelector('[data-payment-retry]')===document.activeElement;
            context.target.innerHTML=markup;context.markup=markup;
            if(focused)context.target.querySelector('[data-payment-retry]')?.focus({preventScroll:true});
        }
        const retry=context.target.querySelector('[data-payment-retry]');
        if(retry)retry.onclick=()=>checkPayment(context,true);
        const open=context.target.querySelector('[data-open-purchased-exam]');
        if(open)open.onclick=async()=>{if(!ctx.paymentViewActive(context))return;open.disabled=true;try{const result=await PlatformAPI.request('premium/purchases/'+context.order.id+'/start',{});if(!ctx.paymentViewActive(context))return;ctx.state.exams[result.exam.id]=result.exam;ctx.state.activeExam=result.exam.id;ctx.go('testing',{id:result.exam.id});}catch(error){if(ctx.paymentViewActive(context))paymentFeedback(context,error.message,true);open.disabled=false;}};
        return true;
    }

async function syncPaidPayment(context){
        if(context.synced||!ctx.paymentAvailable(context))return;
        const snapshot=await PlatformAPI.request('session',undefined,{signal:context.controller.signal,owner:context.owner});
        if(!ctx.paymentViewActive(context))return;
        ctx.applySnapshot(snapshot);ctx.entitlementRefreshPending=false;ctx.updateMembershipViews();ctx.updateUnreadBadge();ctx.updateClassUnread();
        if(context.order.fee_id){
            const targetClass=Number(context.classId),selectedClass=Number(document.querySelector('#class-select')?.value);
            if(ctx.classData&&Number(ctx.classData.class.id)===targetClass){
                const fee=ctx.classData.fees.find(item=>Number(item.id)===Number(context.order.fee_id));
                if(fee){fee.paid_at=context.order.paid_at;const label=context.target.closest('[data-fee-detail]')?.querySelector('.tuition-total .tag');if(label){label.textContent='Đã hoàn thành';label.classList.remove('peach');label.classList.add('sage');}}
            }
            if(selectedClass===targetClass){
                const position={x:scrollX,y:scrollY},dialogScroll=context.dialog?.scrollTop;
                await ctx.loadClass();
                if(!ctx.paymentViewActive(context))return;
                window.scrollTo({left:position.x,top:position.y,behavior:'instant'});
                if(context.dialog)context.dialog.scrollTop=dialogScroll;
            }
        }
        if(ctx.paymentViewActive(context)){context.synced=true;paymentFeedback(context,'');context.target.querySelector('[data-payment-retry]')?.remove();}
    }

async function checkPayment(context,manual=false){
        if(!ctx.paymentAvailable(context)||context.busy||!context.order)return;
        if(context.order.status==='cancelled'||context.order.status==='paid'&&context.synced)return;
        clearTimeout(context.timer);context.busy=true;context.lastCheck=Date.now();
        const retry=context.target.querySelector('[data-payment-retry]');if(retry)retry.disabled=true;
        try{
            if(manual)paymentFeedback(context,'Đang kiểm tra khoản thanh toán…');
            if(context.order.status==='pending'){
                const result=await PlatformAPI.request('payments/'+context.order.id,undefined,{signal:context.controller.signal,owner:context.owner});
                if(!renderPaymentOrder(context,result.order))return;
            }
            if(context.order.status==='paid')await syncPaidPayment(context);
            context.failures=0;
            if(ctx.paymentViewActive(context)&&context.order.status==='pending')paymentFeedback(context,manual?'Chưa có xác nhận thanh toán. Trang vẫn đang tự kiểm tra.':'');
        }catch(error){
            if(error.name!=='AbortError'&&ctx.paymentViewActive(context)){
                if([401,403,404].includes(error.status)){
                    context.target.innerHTML='<p class="payment-feedback is-error" role="alert">Chưa thể đọc đơn thanh toán của tài khoản này. Em hãy đăng nhập lại hoặc liên hệ 5BMath để kiểm tra.</p>';
                    ctx.stopPaymentWatch();return;
                }
                context.failures++;
                paymentFeedback(context,context.order.status==='paid'?'Thanh toán đã thành công; chưa cập nhật được quyền học. Em hãy bấm Cập nhật tài khoản để thử lại.':'Chưa kiểm tra được thanh toán. Trang sẽ thử lại. '+error.message,true);
                if(context.order.status==='paid'){
                    const actions=context.target.querySelector('.payment-actions');
                    if(!actions.querySelector('[data-payment-retry]'))actions.insertAdjacentHTML('afterbegin','<button class="btn dark" type="button" data-payment-retry>Cập nhật tài khoản</button>');
                    actions.querySelector('[data-payment-retry]').onclick=()=>checkPayment(context,true);
                }
            }
        }finally{
            context.busy=false;
            if(ctx.paymentViewActive(context)){const control=context.target.querySelector('[data-payment-retry]');if(control)control.disabled=false;if(context.resumeRequested){context.resumeRequested=false;ctx.resumePaymentCheck();}else schedulePaymentCheck(context);}
        }
    }

async function createPayment(context){
        if(!ctx.paymentAvailable(context)||context.busy)return;
        if(!context.resumeOrderId&&context.body.checkout?.accepted!==true){showCheckout(context);return;}
        context.busy=true;context.target.innerHTML='<p role="status">Đang chuẩn bị thông tin thanh toán…</p>';
        try{
            const result=await PlatformAPI.request(context.resumeOrderId?'payments/'+context.resumeOrderId:'payments',context.resumeOrderId?undefined:context.body,{signal:context.controller.signal,owner:context.owner});
            if(!renderPaymentOrder(context,result.order))return;
        }catch(error){
            if(ctx.paymentViewActive(context)&&error.name!=='AbortError'){
                context.target.innerHTML=`<p class="payment-feedback is-error" role="alert">Chưa tải được thông tin thanh toán. ${ctx.escape(error.message)}</p><div class="actions payment-actions"><button class="btn outline" type="button" data-payment-retry>Thử lại</button>${!context.resumeOrderId?'<button class="btn outline" type="button" data-checkout-edit>Xem lại và sửa</button>':''}${context.resumeOrderId&&error.status===404?ctx.link('Tạo đơn mua VIP','payment','outline'):''}</div>`;
                context.target.querySelector('[data-payment-retry]').onclick=()=>createPayment(context);
                const edit=context.target.querySelector('[data-checkout-edit]');if(edit)edit.onclick=()=>{delete context.body.checkout;context.reviewRendered=false;showCheckout(context);};
            }
        }finally{context.busy=false;if(ctx.paymentViewActive(context)){if(context.resumeRequested){context.resumeRequested=false;ctx.resumePaymentCheck();}else if(context.order?.status==='paid')checkPayment(context);else schedulePaymentCheck(context);}}
    }

async function startPaymentView(target,body,options={}){
        ctx.stopPaymentWatch();
        if(!target||!PlatformAPI.snapshot.authenticated)return;
        const context={target,body,...options,owner:ctx.accountPageOwner,csrf:PlatformAPI.snapshot.csrf,generation:ctx.paymentGeneration,controller:new AbortController(),timer:null,busy:false,order:null,markup:'',failures:0,synced:false,lastCheck:0};
        ctx.paymentWatch=context;
        if(!ctx.paymentAvailable(context)){target.innerHTML='<p class="payment-feedback" role="status">Kết nối mạng để tải thông tin thanh toán.</p>';return;}
        if(context.resumeOrderId)await createPayment(context);else await showCheckout(context);
    }

async function loadPayment() {
        const container=document.querySelector('#payment-content');if(!container)return;
        checkoutStyles();
        if(!document.querySelector('#payment-history'))container.insertAdjacentHTML('afterend','<section class="card card-pad checkout-history" id="payment-history" aria-label="Lịch sử đơn hàng"></section>');
        if(!ctx.live){container.textContent='Đăng nhập trên máy chủ để thanh toán theo tài khoản.';return;}
        const family=PlatformAPI.familyState,requested=ctx.query('childId')||ctx.query('child');
        let beneficiary={};
        if(family?.activeProfile?.type==='parent'){
            const childId=family.selectedChildId;
            if(!childId||(requested&&requested!==String(childId))||PlatformAPI.snapshot.csrf!==family.csrf){
                container.innerHTML='<p>Ba mẹ xác nhận lại con trước khi thanh toán.</p>'+ctx.link('Chọn hồ sơ con','upgrade','outline');
                return;
            }
            beneficiary={beneficiaryId:String(childId),familyContext:family.context};
        }
        const identity=ctx.query('order');
        if(identity!==null&&!/^[1-9][0-9]{0,14}$/.test(identity)){container.innerHTML='<p class="payment-feedback is-error" role="alert">Mã đơn thanh toán không hợp lệ.</p>'+ctx.link('Tạo đơn mua VIP','payment','outline');return;}
        const plan=ctx.query('plan')||'VIP',period=ctx.query('period')||'month';
        if(!['VIP','VIP+'].includes(plan)||!['month','year'].includes(period)){container.textContent='Gói hoặc kỳ đăng ký không hợp lệ.';return;}
        await startPaymentView(container,ctx.query('examProduct')?{examProduct:ctx.query('examProduct')}:{plan,period},{...beneficiary,resumeOrderId:identity===null?null:Number(identity)});
        if(!beneficiary.beneficiaryId||(ctx.paymentWatch&&ctx.paymentViewActive(ctx.paymentWatch)))loadPaymentHistory();
    }
const views = {
zoomRegistration() { return ctx.intro('Đăng ký học Zoom','Cùng thầy cô xây nền tảng Toán và phát triển tư duy.')+'<div class="zoom-svip-plan">'+svipPlan(true)+'</div>'; },
upgrade() { return upgradeView(); },
payment() { return ctx.intro('Thanh toán','Xem lại, sửa lựa chọn và xác nhận trước khi tạo đơn.')+'<section class="card card-pad" id="payment-content">Đang chuẩn bị thông tin…</section><section class="card card-pad checkout-history" id="payment-history" aria-label="Lịch sử đơn hàng"></section>'; }
};
const actions = {
'review-upgrade':async () => {await ctx.mutate('dev/upgrade',{requestKey:ctx.uid()});ctx.refresh();ctx.host.toast('Đã mô phỏng nâng cấp VIP để kiểm tra luồng giới thiệu.');}
};
return {views,actions,mountBillingPeriods,svipPlan,upgradeView,planChildSummary,mountParentPlans,paymentMarkup,checkoutStyles,checkoutEvidenceMarkup,checkoutSummaryMarkup,showCheckout,loadPaymentHistory,schedulePaymentCheck,paymentFeedback,renderPaymentOrder,syncPaidPayment,checkPayment,createPayment,startPaymentView,loadPayment};
}
const api={create};(global.LearningFeatures??={})['commerce']=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
