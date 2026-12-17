'use strict';
const assert=require('node:assert/strict'),calls=[];
global.PlatformAPI={snapshot:{authenticated:true,account:{id:1},csrf:'fixture'},familyContext:'fixture',familyState:null,request(route){return new Promise(resolve=>calls.push({route,resolve}));}};
const game=require('../frontend/game-session.js'),turn=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 const brief=game.get({summary:true}),full=game.get();
 assert.equal(calls.length,1);assert.equal(calls[0].route,'game-claim?view=summary');
 calls[0].resolve({claim:{claimId:'fixture',game:'duel',playMode:'bot'}});await turn();
 assert.equal(calls.length,2);assert.equal(calls[1].route,'game-claim');
 calls[1].resolve({claim:{claimId:'fixture',botBattle:{questions:['fixture question']}}});
 const values=await Promise.all([brief,full]);assert.equal(values[1].botBattle.questions.length,1);
 const fullFirst=game.get(),briefSecond=game.get({summary:true});assert.equal(calls.length,3);
 calls[2].resolve({claim:{claimId:'fixture',botBattle:{questions:['retained']}}});
 const shared=await Promise.all([fullFirst,briefSecond]);assert.deepEqual(shared[0],shared[1]);
 const stale=game.get({summary:true});PlatformAPI.snapshot={authenticated:true,account:{id:2},csrf:'other'};
 calls[3].resolve({claim:{claimId:'previous-owner'}});await assert.rejects(stale,{name:'AbortError'});
 console.log('Game summary/full single-flight ordering and profile binding passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
