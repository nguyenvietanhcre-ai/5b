'use strict';
(() => {
  const app=document.getElementById('weekly-app'),status=document.getElementById('weekly-status');
  if(!app)return;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const money=v=>Number(v).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:6})+' USD';
  const labels={draft:'Chưa tạo nhận xét',running:'Đang tạo nhận xét',ready:'Đã có nhận xét AI',no_activity:'Chưa có hoạt động',needs_review:'Cần kiểm tra · không tự gọi lại',done:'Đã hoàn tất',unknown:'Chưa rõ kết quả · giữ dự phòng',failed:'Cần kiểm tra'};
  let csrf='',data=null,busy=false,preview=null;
  async function request(path='',body){
    const response=await fetch('/api/staff/weekly-reports'+path,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',headers:body?{'Content-Type':'application/json','X-CSRF-Token':csrf}:{},body:body?JSON.stringify(body):undefined});
    const result=await response.json();if(!response.ok)throw new Error(result.error||'Không tải được báo cáo.');return result;
  }
  function childHTML(child){
    const m=child.snapshot.metrics;
    let html=`<article class="weekly-child"><h3>${esc(child.child_name)} <span class="weekly-muted">· Lớp ${child.grade}</span></h3><span class="weekly-badge">${child.plan==='vip_plus'?'VIP+':'VIP'}</span> <span class="weekly-muted">${esc(labels[child.state]||child.state)}</span><p class="weekly-stats">${m.completedVideos} video đánh dấu xong · ${m.submittedExercises} bài luyện${m.firstTotal?`<br>Lần đầu: ${m.firstCorrect}/${m.firstTotal} câu đúng`:''}${m.repeatTotal?` · Ôn lại: ${m.repeatCorrect}/${m.repeatTotal}`:''}</p>`;
    if(child.result){for(const [key,title] of [['learned','Con đã học'],['progress','Điểm tiến bộ'],['review','Nội dung cần ôn']])html+=`<h4>${title}</h4><ul>${child.result[key].map(i=>`<li>${esc(i.text)}</li>`).join('')}</ul>`;
      html+=`<h4>Cùng con tuần tới</h4><ol>${child.result.nextSteps.map(i=>`<li>${esc(i.text)} <a href="${esc(child.activities[i.activityId].href)}">Mở nội dung →</a></li>`).join('')}</ol>`;
    } else if(child.state==='no_activity')html+='<p>Chưa có hoạt động được ghi nhận. Không gọi AI khi chưa đủ dữ liệu.</p>';
    else if(child.state==='draft')html+=`<button class="btn dark" type="button" data-generate="${esc(child.id)}" ${busy?'disabled':''}>Tạo nhận xét bằng Terra</button>`;
    html+=`<details><summary>Xem dữ liệu làm căn cứ</summary><div class="weekly-facts">${child.snapshot.facts.map(f=>`<p><strong>${esc(f.id)}</strong> · ${esc(f.text)}</p>`).join('')||'<p>Chưa có hoạt động.</p>'}</div></details></article>`;return html;
  }
  function render(){
    if(!data)return;
    app.innerHTML=`<section class="weekly-summary" aria-label="Cấu hình báo cáo"><div class="weekly-card"><span>Lịch gửi hiện hành</span><strong class="weekly-value">06:40–06:55</strong><span class="weekly-muted">Từ Chủ Nhật, chia nhiều ngày theo hạn mức còn lại.<br><a href="/quan-tri/email/">Quản lý lịch gửi và email</a><br>Bản AI này chỉ xem trước.</span></div><div class="weekly-card"><span>Ngân sách tháng</span><strong class="weekly-value">${money(data.budget.usedAndReservedUSD)} / $35</strong><span class="weekly-muted">Đã dùng và đang giữ dự phòng · ${esc(data.budget.month)}</span></div><div class="weekly-card"><span>Địa chỉ gửi</span><strong class="weekly-value">hotro@5bmath.vn</strong><span class="weekly-muted">Gộp các con trong một email<br>${data.providerReady?'GPT-6.1 Terra · đã có cấu hình API':'Chưa kết nối OpenAI'}</span></div></section>
    <section class="weekly-card"><h2>Chọn tuần để xem thử</h2><div class="weekly-actions"><label>Ngày thứ Hai đầu tuần<input id="weekly-week" type="date" value="${esc(data.defaultWeek)}"></label><button class="btn dark" data-prepare type="button" ${busy?'disabled':''}>Chuẩn bị báo cáo mẫu</button><button class="btn outline" data-refresh type="button" ${busy?'disabled':''}>Tải lại trạng thái</button></div><p class="weekly-muted">Có gia đình gồm hai con VIP/VIP+, một con Free được loại khỏi báo cáo; gia đình còn lại chưa có hoạt động. Không lấy dữ liệu từ tài khoản học sinh thật.</p></section>`;
    for(const batch of data.batches){
      const families=[...new Set(data.reports.filter(r=>r.batch_id===batch.id).map(r=>r.family_id))];
      for(const family of families){const children=data.reports.filter(r=>r.batch_id===batch.id&&r.family_id===family),ready=children.every(c=>['ready','no_activity'].includes(c.state));
        app.insertAdjacentHTML('beforeend',`<section class="weekly-card"><h2>${family==='garden-demo'?'Gia đình Vườn Nhỏ':'Gia đình Lá Nhỏ'} <span class="weekly-muted">· Tuần ${esc(batch.week)}</span></h2><div class="weekly-children">${children.map(childHTML).join('')}</div><div class="weekly-actions" style="margin-top:18px"><button class="btn dark" type="button" data-capture="${esc(batch.id)}" data-family="${esc(family)}" ${!ready||busy?'disabled':''}>Xem email gộp ${children.length} con</button></div><p class="weekly-muted">Nút này lưu email xem trước. Chưa gửi thư ra ngoài.</p></section>`);
      }
    }
    if(preview){app.insertAdjacentHTML('beforeend','<section class="weekly-card weekly-preview-wrap" id="weekly-email"><h2>Email phụ huynh sẽ nhận</h2><p><strong>'+esc(preview.subject)+'</strong></p><p class="weekly-muted">Từ '+esc(preview.from)+' · '+preview.childCount+' con · Đã lưu bản xem trước · 0 thư gửi ra ngoài</p><button class="btn outline" type="button" data-download>Tải email mẫu (.eml)</button><iframe class="weekly-preview" title="Email tổng kết tuần" sandbox="allow-popups allow-popups-to-escape-sandbox"></iframe></section>');app.querySelector('iframe').srcdoc=preview.html;}
    app.insertAdjacentHTML('beforeend',`<section class="weekly-card"><h2>Nhật ký tạo nhận xét</h2><p class="weekly-muted">Dự phòng tối đa ${money(data.budget.reservationPerCallUSD)} mỗi lượt. Lỗi mạng giữ dự phòng và không tự gọi lại. Tải lại hoặc xem lại báo cáo không gọi AI.</p><div class="weekly-log"><table class="weekly-table"><thead><tr><th>Hồ sơ mẫu</th><th>Trạng thái</th><th>Chi phí / dự phòng</th></tr></thead><tbody>${data.calls.map(c=>`<tr><td>${esc(data.reports.find(r=>r.id===c.report_id)?.child_name||'Báo cáo')}</td><td>${esc(labels[c.state]||c.state)}</td><td>${money(c.charged_micro/1e6)}</td></tr>`).join('')||'<tr><td colspan="3">Chưa gọi API trong bản thử.</td></tr>'}</tbody></table></div></section>`);
  }
  async function load(){data=await request();render();}
  app.addEventListener('click',async event=>{
    const button=event.target.closest('button');if(!button||busy)return;
    if(button.hasAttribute('data-download')){const url=URL.createObjectURL(new Blob([preview.eml],{type:'message/rfc822'}));const a=document.createElement('a');a.href=url;a.download='5BMath-bao-cao-tuan-mau.eml';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);return;}
    const week=document.getElementById('weekly-week')?.value;
    busy=true;status.className='';status.textContent=button.hasAttribute('data-generate')?'Đang tạo nhận xét bằng GPT-6.1 Terra… Có thể mất khoảng một phút.':'Đang xử lý…';render();
    let message='Đã cập nhật.';
    try{
      if(button.hasAttribute('data-prepare')){await request('/prepare',{week});message='Đã chuẩn bị dữ liệu mẫu. Chọn Tạo nhận xét bằng Terra cho từng con.';}
      else if(button.dataset.generate){const result=await request('/generate',{reportId:button.dataset.generate});message=result.cached?'Đang hiển thị kết quả đã lưu; không gọi AI lại.':'Đã tạo và lưu nhận xét AI. Chi phí ước tính '+money(result.usage.estimatedCostUSD)+'.';}
      else if(button.dataset.capture){preview=await request('/capture',{batchId:button.dataset.capture,familyId:button.dataset.family});message='Đã lưu email xem trước; chưa gửi ra ngoài.';}
      await load();status.textContent=message;
    }catch(error){status.textContent=error.message;status.className='weekly-error';try{await load();}catch(_){}}
    finally{busy=false;render();if(preview&&button.dataset.capture)document.getElementById('weekly-email')?.scrollIntoView({behavior:'smooth',block:'start'});}
  });
  (async()=>{try{const session=await fetch('/api/staff/session',{cache:'no-store',credentials:'same-origin'}).then(r=>r.json());if(!session.authenticated||session.user.role!=='admin'){status.innerHTML='Anh cần <a href="/quan-tri/">đăng nhập quản trị</a> rồi quay lại trang này.';return;}csrf=session.csrf;await load();status.textContent='Đã sẵn sàng. Chưa gửi email ra ngoài.';}catch(error){status.textContent=error.message;status.className='weekly-error';}})();
})();
