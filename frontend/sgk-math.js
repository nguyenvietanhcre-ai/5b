(function(g){'use strict';
const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function text(value){const s=String(value??'');let out='',last=0;const re=/(?<![\d/])(\d+(?:[ \u00a0]\d{3})*)\/(\d+(?:[ \u00a0]\d{3})*)(?![\d/])/g;for(const m of s.matchAll(re)){out+=escape(s.slice(last,m.index))+`<math xmlns="http://www.w3.org/1998/Math/MathML" aria-label="${escape(m[0])}"><mfrac><mn>${escape(m[1])}</mn><mn>${escape(m[2])}</mn></mfrac></math>`;last=m.index+m[0].length;}return (out+escape(s.slice(last))).replace(/\n/g,'<br>');}
g.SgkMath={text,escape};if(typeof module!=='undefined')module.exports=g.SgkMath;
})(globalThis);
