/* Presentation contract v1. Controllers keep raw submit values and server authority. */
(function(global){'use strict';
 const view=global.SolutionView||(typeof require==='function'?require('./solution-view.js'):null);
 const providers=new Set(['main','pilot','trial']);
 function doing(raw={},options={}){
  const provider=providers.has(options.provider)?options.provider:'main';
  const mode=raw.responseMode||options.responseMode||(raw.options?.length?'choice':'typed');
  const choices=(Array.isArray(raw.options)?raw.options:[]).map((option,index)=>{
   const object=option&&typeof option==='object';
   const value=provider==='trial'&&object?(option.id??option.value??index):option;
   const mapped=raw.optionDisplayByValue&&typeof raw.optionDisplayByValue==='object';
   const text=mapped?(typeof raw.optionDisplayByValue[value]==='string'&&Object.hasOwn(raw.optionDisplayByValue,value)?raw.optionDisplayByValue[value]:String(value)):typeof raw.optionDisplay?.[index]==='string'?raw.optionDisplay[index]:object?String(option.text||option.label||''):String(option);
   return Object.freeze({key:String(raw.id??raw.contentKey??'question')+':'+index,submitValue:value,text,label:String.fromCharCode(65+index)});
  });
  const prompt=Array.isArray(raw.prompt)?raw.prompt:null;
  // Only fields needed for doing a question enter this object; no answer/solution/rule.
  return Object.freeze({schemaVersion:1,provider,id:raw.id??raw.contentKey??null,revision:raw.revision??raw.versionId??null,
   stem:Object.freeze({blocks:prompt,text:typeof raw.prompt==='string'?raw.prompt:String(raw.text??'')}),
   response:Object.freeze({mode:mode==='choice'?'choice':'typed',kind:raw.answerKind||'auto',guide:raw.inputGuide||null,unit:raw.unit||'',choices:Object.freeze(choices)}),
   diagram:raw.sampleDiagram||null});
 }
 function choices(raw,options={}){return doing(raw,options).response.choices;}
 function fields(raw={}){
  if(Array.isArray(raw.answerFields)&&raw.answerFields.length)return raw.answerFields.map(f=>({...f,id:String(f.id),kind:f.kind||'text'}));
  return (Array.isArray(raw.answerGroups)?raw.answerGroups:[]).flatMap(group=>(group.inputs||[]).map(f=>({id:String(f.input_id),groupId:group.group_id,label:f.label,kind:f.input_type||'text',unit:f.suffix_unit||'',options:f.options||[],min:f.min,max:f.max})));
 }
 function fieldValues(raw,answer){
  const list=fields(raw);let values={};try{const parsed=JSON.parse(String(answer||'{}'));if(parsed&&typeof parsed==='object'&&!Array.isArray(parsed))values=parsed;}catch{}
  if(list.length===1&&!String(answer||'').trim().startsWith('{'))values[list[0].id]=String(answer??'');
  return Object.fromEntries(list.map(f=>[f.id,typeof values[f.id]==='string'?values[f.id]:typeof values[f.id]==='number'?String(values[f.id]):'']));
 }
 function serializeField(raw,answer,id,value){const values=fieldValues(raw,answer);if(Object.hasOwn(values,id))values[id]=String(value);return JSON.stringify(values);}
 function answerComplete(raw,answer){const list=fields(raw);if(!list.length)return Boolean(String(answer??'').trim());const values=fieldValues(raw,answer);return list.filter(f=>!f.optional).every(f=>values[f.id].trim());}
 function answerDisplay(raw,answer){const list=fields(raw);if(!list.length)return String(answer??'').trim()||'Chưa trả lời';const values=fieldValues(raw,answer);return list.map(f=>(f.label||'Đáp số')+': '+(values[f.id]||'Chưa trả lời')+(values[f.id]&&f.unit?' '+f.unit:'')).join('; ');}
 function answerControls(raw,answer,options={}){
  const list=fields(raw),values=fieldValues(raw,answer),groups=Array.isArray(raw.answerGroups)?raw.answerGroups:[],prefix=options.idPrefix||'native-answer',e=view.escape;
  let previous=null;const html=list.map((f,n)=>{
   const group=groups.find(g=>g.group_id===f.groupId),repeatsLabel=group?.inputs?.length===1&&group.label===f.label,heading=group&&group.group_id!==previous&&groups.length>1&&!repeatsLabel?'<p class="native-answer-group">'+e(group.label||'Phần trả lời')+'</p>':'';previous=f.groupId;
   const id=n===0&&options.firstId?options.firstId:prefix+'-'+n,label=f.label||'Đáp số',common=' id="'+e(id)+'" data-native-answer-field="'+e(f.id)+'"'+(options.disabled?' disabled':'')+' aria-label="'+e(label+(f.unit?' ('+f.unit+')':''))+'"';
   const input=f.kind==='select'?'<select'+common+'><option value="">Chọn câu trả lời</option>'+(f.options||[]).map(option=>{const object=option&&typeof option==='object',value=object?String(option.value??option.id??option.label??''):String(option),text=object?String(option.label??option.text??value):value;return '<option value="'+e(value)+'"'+(values[f.id]===value?' selected':'')+'>'+e(text)+'</option>';}).join('')+'</select>':f.kind==='explanation'?'<textarea'+common+' rows="8" maxlength="20000" autocomplete="off">'+e(values[f.id])+'</textarea>':'<input'+common+' type="text" maxlength="2000" autocomplete="off" autocapitalize="off" spellcheck="false" value="'+e(values[f.id])+'">';
   return heading+'<div class="native-answer-field"><label for="'+e(id)+'">'+e(label)+'</label><div class="native-answer-value">'+input+(f.unit?'<span class="native-answer-unit">'+e(f.unit)+'</span>':'')+'</div></div>';
  }).join('');return '<div class="native-answer-fields">'+html+'</div>'+(options.saveStatus?'<span id="answer-save-status" role="status"></span>':'');
 }
 function nativeFigures(items){return (items||[]).map(image=>{const src=String(image.src||image.dataUrl||'');return /^data:image\/(?:png|jpeg|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$/.test(src)?view.figure(src,image.alt||'Hình minh họa câu hỏi'):'';}).join('');}
 function prompt(raw,options={}){
  const model=doing(raw,options),tag=['p','h2','h3'].includes(options.tag)?options.tag:'h2';
  const text=options.renderText?options.renderText(model.stem.text):options.multiline?view.escape(model.stem.text).replace(/\n/g,'<br>'):(global.SgkMath?global.SgkMath.text(model.stem.text):view.text(model.stem.text));
  const attrs=(options.id?' id="'+view.escape(options.id)+'"':'')+(options.className?' class="'+view.escape(options.className)+'"':'')+(options.tabIndex!==undefined?' tabindex="'+Number(options.tabIndex)+'"':'');
  const readable=Array.isArray(raw.promptLines)&&raw.promptLines.length;
  const render=global.SgkMath?global.SgkMath.text:view.text;
  const usedPictures=new Set(),native=Array.isArray(raw.nativePrompt)&&raw.nativePrompt.length&&!raw.nativePrompt.some(Array.isArray)&&global.StudySolution?.nativeBlocks;
  const nativeBody=native?global.StudySolution.nativeBlocks(raw.nativePrompt,{renderMedia:media=>{const found=(raw.nativeDiagrams||[]).find(image=>image.sha256===(media.sha256||media.assetId));if(found)usedPictures.add(found.sha256);return found?nativeFigures([found]):'';}}):'';
  const body=native?`<div${attrs}>${nativeBody}</div>`:readable?`<div${attrs}>${raw.promptLines.map(line=>'<p>'+render(line)+'</p>').join('')}</div>`:model.stem.blocks&&options.renderBlocks?options.renderBlocks(model.stem.blocks):`<${tag}${attrs}>${text}</${tag}>`;
  const table=raw.dataTable?.rows?'<div class="sgk-data-scroll"><table class="sgk-data-table"><caption>Số liệu trong đề bài</caption>'+raw.dataTable.rows.map((row,i)=>'<tr>'+row.map(cell=>'<'+(i===0?'th scope="col"':'td')+'>'+render(String(cell))+'</'+(i===0?'th':'td')+'>').join('')+'</tr>').join('')+'</table></div>':'';
  const visual=raw.visual?'<div data-journey-visual="'+view.escape(JSON.stringify(raw.visual))+'"></div>':'';
  return body+table+(table?'':diagram({sampleDiagram:model.diagram},{className:options.diagramClass}))+nativeFigures((raw.nativeDiagrams||[]).filter(image=>!usedPictures.has(image.sha256)))+visual;
 }
 function diagram(raw,options={}){const html=view.sampleFigure(raw);return options.className?html.replace('class="solution-diagram-figure"','class="'+view.escape(options.className)+'"'):html;}
 function review(raw={}){
  // Only use payloads already authorized by the server. This function grants no access.
  const allowed=['answer','correct','solution','steps','thinking','keyPoint','check','extension','choiceRationales','sampleBand','solutionMode','summary','nativeLesson','nativeSummary','nativeDiagrams','nativeSolutionDiagrams'];
  const result={};for(const key of allowed)if(Object.hasOwn(raw,key))result[key]=raw[key];
  return Object.freeze(result);
 }
 const api={doing,choices,prompt,diagram,review,fields,fieldValues,serializeField,answerComplete,answerDisplay,answerControls,nativeFigures};global.QuestionFrame=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
