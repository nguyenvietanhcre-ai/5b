'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const {create}=require('../frontend/learning-modules/practice.js');
test('AI scores round decimal half values and trim all trailing zeroes',()=>{
 const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path'),sandbox={};vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frontend/practice-ai.js'),'utf8'),sandbox);
 for(const [value,want]of [[1,'1'],[.6,'0.6'],[1.005,'1.01'],[9.995,'10'],[6.666,'6.67']])assert.equal(sandbox.PracticeAI.formatScore(value),want);
});
function setup(){
 const calls=[],exam={id:'99',revision:0,answers:{},questions:[{id:'1'},{id:'2'}]},drafts=new Map();let release=null,block=false;
 global.document={querySelector:()=>null,querySelectorAll:()=>[]};global.window={PracticeSession:{backup:()=>{}}};
 global.PlatformAPI={snapshot:{account:{id:7}},request:async(route,body,options)=>{calls.push({route,body,options});if(block){block=false;await new Promise(r=>release=r);}return {exam:{revision:exam.revision+1}};}};
 const ctx={live:true,state:{exams:{'99':exam}},query:()=> '99',examDrafts:drafts,learnerBackgroundAllowed:()=>true,host:{toast:()=>{}},questionFrame:{fields:()=>[]}};
 const service=create(ctx),input=(p,value)=>({value,dataset:{position:String(p),questionId:String(p)}});
 return {service,calls,exam,drafts,input,block:()=>block=true,release:()=>release()};
}
test('typing is local; explicit boundary saves latest value once; clean flush sends nothing',async()=>{
 const s=setup();for(let n=0;n<20;n++)s.service.rememberExamAnswer(s.input(1,String(n)));
 await new Promise(r=>setTimeout(r,500));assert.equal(s.calls.length,0);
 await s.service.flushExamDrafts();assert.equal(s.calls.length,1);assert.equal(s.calls[0].body.answer,'19');assert.equal(s.drafts.size,0);
 await s.service.flushExamDrafts();assert.equal(s.calls.length,1);
});
test('typing in next question during slow save stays local until next boundary',async()=>{
 const s=setup();s.service.rememberExamAnswer(s.input(1,'first'));s.block();const first=s.service.flushExamDrafts();
 s.service.rememberExamAnswer(s.input(2,'next question'));s.release();await first;
 assert.equal(s.calls.length,1);assert.equal(s.drafts.size,1);assert.equal(s.exam.answers['2'],'next question');
 await s.service.flushExamDrafts({keepalive:true});assert.equal(s.calls.length,2);assert.equal(s.calls[1].options.keepalive,true);assert.equal(s.calls[1].body.position,2);
});
test('multiple boundaries serialize revisions and retain later edits',async()=>{
 const s=setup();s.service.rememberExamAnswer(s.input(1,'A'));s.block();const one=s.service.flushExamDrafts();
 s.service.rememberExamAnswer(s.input(1,'B'));const two=s.service.flushExamDrafts();s.service.rememberExamAnswer(s.input(2,'unsent'));
 assert.equal(s.calls.length,1);s.release();await Promise.all([one,two]);assert.equal(s.calls.length,2);
 assert.deepEqual(s.calls.map(c=>c.body.revision),[0,1]);assert.deepEqual(s.calls.map(c=>c.body.answer),['A','B']);assert.equal(s.drafts.size,1);
});
test('failed save keeps edited work for recovery instead of claiming saved',async()=>{
 const s=setup();s.service.rememberExamAnswer(s.input(1,'offline'));global.PlatformAPI.request=async()=>{throw Error('Offline');};
 await assert.rejects(s.service.flushExamDrafts(),/Offline/);assert.equal(s.drafts.size,1);assert.equal(s.exam.answers['1'],'offline');
});
