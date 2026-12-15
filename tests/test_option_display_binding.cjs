const test=require('node:test'),assert=require('node:assert/strict');
const frame=require('../frontend/question-frame.js');
test('readable choice labels follow submitted values even when positional display is stale',()=>{
 const raw={id:'1',options:['wrong','right'],optionDisplay:['Đúng','Sai'],optionDisplayByValue:{right:'Đúng',wrong:'Sai'}};
 const choices=frame.choices(raw,{provider:'main'});
 assert.deepEqual(choices.map(c=>[c.label,c.submitValue,c.text]),[['A','wrong','Sai'],['B','right','Đúng']]);
 assert.equal(raw.optionDisplay[0],'Đúng');
});
test('an unknown mapped value shows itself rather than an unrelated positional label',()=>{
 const choices=frame.choices({options:['unknown'],optionDisplay:['Đúng'],optionDisplayByValue:{right:'Đúng'}});
 assert.equal(choices[0].text,'unknown');assert.equal(choices[0].submitValue,'unknown');
});
test('trial object choices retain their existing opaque identifiers and visible text',()=>{
 const choices=frame.choices({options:[{id:'choice-1',text:'Lựa chọn một'}]},{provider:'trial'});
 assert.equal(choices[0].submitValue,'choice-1');assert.equal(choices[0].text,'Lựa chọn một');
});
