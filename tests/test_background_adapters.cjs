'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../frontend/learning.js'),'utf8');
const adapter=source.slice(source.indexOf('const PracticeScratchpad ='),source.indexOf('const LearningApp ='));
let calls=0,options;
const promise=Promise.resolve('server-ack'),context={document:{},window:{PracticeScratchpad:{flush(value){calls++;options=value;return promise;}}}};
const result=vm.runInNewContext(adapter+';PracticeScratchpad.flush({keepalive:true});',context);
assert.equal(result,promise);assert.equal(calls,1);assert.equal(options.keepalive,true);
console.log('Browser practice adapter forwards flush promise/options to the active scratch module PASS');

(async()=>{
 const {create}=require('../frontend/learning-modules/practice.js');let scratchCalls=0,requests=0,runIdle;
 global.document={hidden:false,querySelector:()=>null,querySelectorAll:()=>[]};global.window={PracticeSession:{backup(){}}};
 global.PlatformAPI={snapshot:{account:{id:1}},request:async()=>{requests++;return{exam:{revision:1}};}};
 const exam={id:'21',revision:0,answers:{},questions:[{id:'1'}]},ctx={live:true,state:{exams:{'21':exam}},query:()=> '21',examDrafts:new Map(),learnerBackgroundAllowed:()=>true,host:{toast(){}},questionFrame:{fields:()=>[]},PracticeScratchpad:{async flush(){scratchCalls++;}}};
 const service=create(ctx),original=setTimeout;global.setTimeout=(fn,ms)=>{assert.equal(ms,10000);runIdle=fn;return null;};
 try{service.rememberExamAnswer({value:'7',dataset:{position:'1',questionId:'1'}});}finally{global.setTimeout=original;}
 runIdle();await new Promise(setImmediate);assert.equal(requests,1);assert.equal(scratchCalls,0,'Answer idle timer must not prematurely flush a newer note');
 await service.flushExamDrafts();assert.equal(scratchCalls,1,'Explicit boundary must await scratch flush');
 console.log('Answer idle and explicit scratch boundaries remain independent PASS');
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
