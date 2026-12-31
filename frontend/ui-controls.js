/* Shared button primitives. Callers own events, permissions and request state. */
(function (global) {
    'use strict';
    const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
    function markup(label, {kind = 'outline', actionAttribute, action, icon = '', extra = ''} = {}) {
        if (!/^data-[a-z-]+$/.test(actionAttribute)) throw new TypeError('Button action attribute required');
        // icon/extra are trusted application markup, never question or account text.
        return `<button class="btn ${escape(kind)}" type="button" ${actionAttribute}="${escape(action)}" ${extra}>${icon}${escape(label)}</button>`;
    }
    function create(document, label, {className = '', type = 'button', onClick} = {}) {
        const button = document.createElement('button');
        button.className = ['btn', className].filter(Boolean).join(' ');
        button.type = type;
        button.textContent = String(label ?? '');
        if (onClick) button.addEventListener('click', onClick);
        return button;
    }
    function showExportError(error) {
        const dialog=document.createElement('dialog');dialog.className='card card-pad export-check-dialog';dialog.style.maxWidth='min(32rem,calc(100vw - 2rem))';
        const title=document.createElement('h2');title.className='modal-title';const network=error?.name==='TypeError';const slow=error?.code==='REQUEST_TIMEOUT'||error?.name==='TimeoutError'||error?.name==='ExportPendingError';title.textContent=slow?'Chưa nhận được kết quả':network?'Chưa thể kết nối':'Chưa thể xuất đề';
        const message=document.createElement('p');message.textContent=network?'Kết nối bị gián đoạn. Em hãy kiểm tra mạng rồi thử lại. Lựa chọn của em vẫn được giữ.':error?.message||'Chưa thể hoàn tất. Em hãy thử lại.';
        const actions=document.createElement('div');actions.className='actions';const button=create(document,'Đã hiểu',{className:'dark',onClick:()=>dialog.close()});actions.append(button);dialog.append(title,message,actions);document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove(),{once:true});dialog.showModal();button.focus();return dialog;
    }
    const api = {markup, create, showExportError};
    global.UIControls = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
