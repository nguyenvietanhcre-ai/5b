import assert from 'node:assert/strict';
import {createLedger,createSqlBridge,createBulkSqlBridge} from './cursor_stats.mjs';

const labels=['http.exam','job.history','unscoped'];
function fixture(n=3) {
  let calls=0,last;
  const sql={exec(...args){
    calls++;
    if(args[0]==='exec-error')throw new Error('native exec error');
    let i=0,bad,read=0;
    const rows=Array.from({length:n},(_,index)=>({n:index,v:index===0?null:'🍀'}));
    last={
      columnNames:['n','v'],get rowsRead(){if(bad instanceof Error)throw bad;return bad===undefined?read:bad;},rowsWritten:2,
      next(){if(i===n)return{done:true};read++;return{done:false,value:rows[i++]};},
      toArray(){return Array.from(this);},
      one(){const values=this.toArray();if(values.length!==1)throw new Error('native one error');return values[0];},
      raw(){const c=this;return{next(){const r=c.next();return r.done?r:{done:false,value:[r.value.n,r.value.v]};},
        toArray(){return Array.from(this);},[Symbol.iterator](){return this;}};},
      [Symbol.iterator](){return this;},fault(value){bad=value;}
    };
    return last;
  }};
  const ledger=createLedger(labels,256,1),bridge=createSqlBridge(sql,ledger);
  bridge.selectLabel('http.exam');
  return{ledger,bridge,get calls(){return calls;},get raw(){return last;}};
}
let tests=0;
function test(name,callback){callback();tests++;}
function row(f,label='http.exam'){return f.ledger.snapshot().series[label];}

for(const n of[0,1,10,50,200,1000,5000]){
  test('full and repeated done '+n,()=>{
    const f=fixture(n),cur=f.bridge.exec('synthetic-secret@example.test','fake-token');
    assert.equal(Array.from(cur).length,n);assert.equal(row(f).rowsRead,n);
    assert.equal(row(f).rowsWritten,2);assert.equal(row(f).partialCursors,0);
    assert.deepEqual(cur.toArray(),[]);assert.equal(row(f).rowsRead,n);assert.equal(f.calls,1);
    assert(!JSON.stringify(f.ledger.snapshot()).includes('synthetic'));
  });
}
test('shared raw and next position',()=>{
  const f=fixture(),cur=f.bridge.exec('x'),a=cur.raw(),b=cur.raw();
  assert.deepEqual(a.next().value,[0,null]);assert.equal(b.next().value[0],1);
  assert.deepEqual(cur.toArray(),[{n:2,v:'🍀'}]);assert.equal(row(f).rowsRead,3);assert.equal(f.calls,1);
});
test('partial and abandoned',()=>{
  const f=fixture(),cur=f.bridge.exec('x');assert.equal(row(f).rowsRead,0);
  assert.equal(row(f).partialCursors,1);cur.next();assert.equal(row(f).rowsRead,1);
  assert.equal(row(f).partialCursors,1);assert.equal(f.calls,1);
});
test('one exceptions retain error and partial',()=>{
  for(const n of[0,1,3]){
    const f=fixture(n),cur=f.bridge.exec('x');
    if(n===1)assert.equal(cur.one().n,0);else assert.throws(()=>cur.one(),/native one error/);
    assert.equal(row(f).consumeErrors,n===1?0:1);assert.equal(row(f).partialCursors,n===1?0:1);
  }
});
test('epoch blocks late success and errors',()=>{
  const f=fixture(),cur=f.bridge.exec('x');cur.next();f.ledger.reset(2);
  const before=f.ledger.snapshot();cur.toArray();assert.throws(()=>cur.one(),/native one error/);
  assert.deepEqual(f.ledger.snapshot(),before);
});
test('label captured and namespaces isolated',()=>{
  const f=fixture(),other=fixture();const cur=f.bridge.exec('x');
  f.bridge.selectLabel('job.history');f.bridge.exec('y').toArray();cur.toArray();
  assert.equal(row(f).rowsRead,3);assert.equal(row(f,'job.history').rowsRead,3);
  assert.deepEqual(other.ledger.snapshot().series,{});
});
test('counter failure/decrease uses watermark and never reexecutes',()=>{
  for(const value of[-1,null,true,NaN,Infinity,0.5,2**53,new Error('fake getter error')]){
    const f=fixture(),cur=f.bridge.exec('x');cur.next();f.raw.fault(value);
    assert.equal(cur.toArray().length,2);assert.equal(row(f).unknownRows,1);
    assert.equal(row(f).rowsRead,1);assert.equal(row(f).partialCursors,0);assert.equal(f.calls,1);
  }
});
test('telemetry exceptions preserve data and original errors',()=>{
  const f=fixture();f.ledger.add=()=>{throw new Error('fake telemetry failure');};
  assert.equal(f.bridge.exec('x').toArray().length,3);assert.equal(f.calls,1);
  assert.equal(f.ledger.snapshot().loss,true);
  assert.throws(()=>f.bridge.exec('exec-error'),/native exec error/);assert.equal(f.calls,2);
});
test('fixed cardinality cap reports loss',()=>{
  const ledger=createLedger(labels,1,1);
  ledger.add(1,'http.exam',{rowsRead:1});ledger.add(1,'job.history',{rowsRead:2});
  assert.equal(Object.keys(ledger.snapshot().series).length,1);assert.equal(ledger.snapshot().dropped,1);
});
test('row and blob values preserve reference and types',()=>{
  const bytes=new Uint8Array([0,255]),source={columnNames:['v'],rowsRead:0,rowsWritten:0,
    toArray(){this.rowsRead++;return[bytes,null,9223372036854775807n,'🍀'];}};
  const ledger=createLedger(labels,256,1),bridge=createSqlBridge({exec(){return source;}},ledger);
  const result=bridge.exec('x').toArray();assert.equal(result[0],bytes);assert.equal(result[1],null);
  assert.equal(result[2],9223372036854775807n);assert.equal(result[3],'🍀');
});
test('native identity and fresh descriptors retained',()=>{
  const f=fixture(),cur=f.bridge.exec('x');assert.equal(cur,f.raw);
  const other=fixture();other.bridge.exec('x');
  const nativePrototype=Object.getPrototypeOf(cur);
  assert.equal(nativePrototype,Object.prototype);
  assert.equal(Object.getOwnPropertyDescriptor(cur,'next').enumerable,false);
  assert.equal(cur[Symbol.iterator](),cur);
  assert.equal(cur.raw()[Symbol.iterator]().next().value[0],0);
  cur.toArray();assert.equal(row(f).rowsRead,3);
});
test('raw array nested next errors counted once',()=>{
  const failure=new Error('original failure');
  const source={rowsRead:0,rowsWritten:0,next(){throw failure;},
    raw(){return{next(){return source.next();},toArray(){return Array.from(this);},[Symbol.iterator](){return this;}};}};
  const ledger=createLedger(labels,256,1),bridge=createSqlBridge({exec(){return source;}},ledger);
  bridge.selectLabel('http.exam');const cur=bridge.exec('x');
  assert.throws(()=>cur.raw().toArray(),error=>error===failure);
  assert.equal(ledger.snapshot().series['http.exam'].consumeErrors,1);
  assert.equal(ledger.snapshot().series['http.exam'].partialCursors,1);
  assert.equal(ledger.snapshot().series['http.exam'].unknownRows,0);
});

test('zero column DML is complete without consumption but RETURNING stays lazy',()=>{
  for(const names of[[],['id']]){
    let consumed=0;
    const source={columnNames:names,rowsRead:4,rowsWritten:2,toArray(){consumed++;return[];}};
    const ledger=createLedger(labels,256,1),bridge=createSqlBridge({exec(){return source;}},ledger);
    bridge.selectLabel('http.exam');assert.equal(bridge.exec('x'),source);
    let row=ledger.snapshot().series['http.exam'];
    assert.equal(consumed,0);assert.equal(row.rowsRead,4);assert.equal(row.rowsWritten,2);
    assert.equal(row.partialCursors,names.length?1:0);assert.equal(row.unknownRows,0);
    source.toArray();row=ledger.snapshot().series['http.exam'];
    assert.equal(consumed,1);assert.equal(row.rowsRead,4);assert.equal(row.rowsWritten,2);assert.equal(row.partialCursors,0);
  }
});
test('sealed cursors preserve rows and report incomplete statistics',()=>{
  for(const seal of[Object.preventExtensions,Object.freeze]){
    let consumed=0;
    const source=seal(Object.assign(Object.create({toArray(){consumed++;return[7];}}),{rowsRead:0,rowsWritten:0}));
    const ledger=createLedger(labels,256,1);const bridge=createSqlBridge({exec(){return source;}},ledger);
    bridge.selectLabel('http.exam');const cur=bridge.exec('x');
    assert.equal(cur,source);assert.equal(consumed,0);assert.deepEqual(cur.toArray(),[7]);
    const row=ledger.snapshot().series['http.exam'];assert.equal(row.unknownRows,1);assert.equal(row.partialCursors,1);
  }
});
test('failed partial installation restores every original own descriptor',()=>{
  const source={rowsRead:0,rowsWritten:0,next(){return{done:true};},toArray(){return[];}};
  Object.defineProperty(source,'one',{value(){return 1;},configurable:false,writable:false});
  const before=Object.getOwnPropertyDescriptors(source);
  const ledger=createLedger(labels,256,1),bridge=createSqlBridge({exec(){return source;}},ledger);
  bridge.selectLabel('http.exam');assert.equal(bridge.exec('x'),source);
  assert.deepEqual(Object.getOwnPropertyDescriptors(source),before);
  assert.equal(ledger.snapshot().series['http.exam'].unknownRows,1);
});
test('unknown label maps to unscoped without text or binds',()=>{
  const f=fixture();f.bridge.selectLabel('private-profile-token');f.bridge.exec('secret-sql','secret-bind').toArray();
  assert.equal(row(f,'unscoped').rowsRead,3);
  assert(!JSON.stringify(f.ledger.snapshot()).includes('secret'));
  assert(!JSON.stringify(f.ledger.snapshot()).includes('private'));
});
test('scoped exec forwards original arguments once and captures its own label',()=>{
  const f=fixture();const cur=f.bridge.execScoped('job.history','synthetic-query','synthetic-bind');
  f.bridge.exec('another-query').toArray();cur.toArray();
  assert.equal(f.calls,2);assert.equal(row(f).rowsRead,3);assert.equal(row(f,'job.history').rowsRead,3);
  assert(!JSON.stringify(f.ledger.snapshot()).includes('synthetic'));
});
test('scoped exec error preserves original error without retry',()=>{
  const f=fixture();assert.throws(()=>f.bridge.execScoped('http.exam','exec-error'),/native exec error/);
  assert.equal(f.calls,1);assert.deepEqual(f.ledger.snapshot().series,{});
});
test('scoped unknown label is bounded unscoped',()=>{
  const f=fixture();f.bridge.execScoped('secret-label','x').toArray();
  assert.equal(row(f,'unscoped').rowsRead,3);assert(!JSON.stringify(f.ledger.snapshot()).includes('secret-label'));
});
function arrayRaw(rows,onEnd=()=>{}){let i=0,ended=false;return{next(){if(i<rows.length)return{done:false,value:rows[i++]};if(!ended){ended=true;onEnd();}return{done:true};}};}
test('complete result preserves data and keeps only scalar statistics',()=>{
  const ledger=createLedger(labels,256,1),rows=[[1,'private-row',null,new Uint8Array([0,255])]];let calls=0;
  const root={exec(sql,bind){calls++;assert.equal(sql,'private SQL');assert.equal(bind,'private bind');return{columnNames:['n','v','z','b'],rowsRead:7,rowsWritten:2,raw(){return arrayRaw(rows);}};}};
  const value=createBulkSqlBridge(root,ledger).execRawScoped('http.exam','private SQL','private bind');
  assert.equal(calls,1);assert.deepEqual(value[1],rows);assert.deepEqual(value[0],['n','v','z','b']);
  assert.deepEqual(ledger.snapshot().series['http.exam'],{rowsRead:7,rowsWritten:2,partialCursors:0,unknownRows:0,consumeErrors:0});
  const text=JSON.stringify(ledger.snapshot());for(const secret of ['private SQL','private bind','private-row'])assert(!text.includes(secret));
});
test('disabled complete-result reader never inspects statistics',()=>{
  let calls=0,stats=0;const rows=[[1]];
  const root={exec(){calls++;return{columnNames:['n'],get rowsRead(){stats++;throw Error('stats');},get rowsWritten(){stats++;throw Error('stats');},raw(){return arrayRaw(rows);}};}};
  assert.deepEqual(createBulkSqlBridge(root).execRawScoped(null,'x')[1],rows);assert.equal(calls,1);assert.equal(stats,0);
});
test('complete-result SQL failure is counted once and preserves exception',()=>{
  const ledger=createLedger(labels,256,1),error=Error('original SQL error');let calls=0;
  const bridge=createBulkSqlBridge({exec(){calls++;throw error;}},ledger);
  assert.throws(()=>bridge.execRawScoped('http.exam','x'),e=>e===error);assert.equal(calls,1);
  const row=ledger.snapshot().series['http.exam'];assert.equal(row.fastExecErrors,1);assert.equal(row.unknownRows,1);assert.equal(row.consumeErrors,0);assert.equal(row.partialCursors,0);
});
test('complete-result consume failure is partial and never retried',()=>{
  const ledger=createLedger(labels,256,1),error=Error('original consume error');let calls=0,consumes=0;
  const bridge=createBulkSqlBridge({exec(){calls++;return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return{next(){consumes++;throw error;}};}};}},ledger);
  assert.throws(()=>bridge.execRawScoped('http.exam','x'),e=>e===error);assert.equal(calls,1);assert.equal(consumes,1);
  const row=ledger.snapshot().series['http.exam'];assert.equal(row.rowsRead,1);assert.equal(row.consumeErrors,1);assert.equal(row.partialCursors,1);assert.equal(row.fastExecErrors,undefined);
});
test('bad final statistics cannot discard a successfully consumed result',()=>{
  const ledger=createLedger(labels,256,1),rows=[[1]];let calls=0;
  const root={exec(){calls++;return{columnNames:['n'],get rowsRead(){throw Error('stats');},rowsWritten:0,raw(){return arrayRaw(rows);}};}};
  assert.deepEqual(createBulkSqlBridge(root,ledger).execRawScoped('http.exam','x')[1],rows);assert.equal(calls,1);
  assert.equal(ledger.snapshot().series['http.exam'].unknownRows,1);assert.equal(ledger.snapshot().series['http.exam'].partialCursors,0);
});
test('complete-result observation cannot pollute a reset epoch',()=>{
  const ledger=createLedger(labels,256,1),rows=[[1]];let calls=0;
  const root={exec(){calls++;return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw(rows,()=>ledger.reset(2));}};}};
  assert.deepEqual(createBulkSqlBridge(root,ledger).execRawScoped('http.exam','x')[1],rows);assert.equal(calls,1);assert.deepEqual(ledger.snapshot().series,{});
});
test('ledger failure never replays or loses a complete result',()=>{
  const ledger=createLedger(labels,256,1),rows=[[1]];let calls=0;ledger.add=()=>{throw Error('collector');};
  const root={exec(){calls++;return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw(rows);}};}};
  assert.deepEqual(createBulkSqlBridge(root,ledger).execRawScoped('http.exam','x')[1],rows);assert.equal(calls,1);assert.equal(ledger.loss,true);
});
function largeFixture(n,blobBytes=0,failAfter=-1){
  const ledger=createLedger(labels,256,1),rows=Array.from({length:n},(_,i)=>[i,blobBytes?new Uint8Array(blobBytes):i]);
  const error=Error('original tail error');let index=0,calls=0;
  const root={exec(){calls++;return{columnNames:['n','v'],get rowsRead(){return index;},rowsWritten:0,raw(){return{next(){if(index===failAfter)throw error;if(index===n)return{done:true};return{done:false,value:rows[index++]};}};}};}};
  return{ledger,rows,error,bridge:createBulkSqlBridge(root,ledger),get calls(){return calls;},get read(){return index;}};
}
test('row budget streams the same cursor and includes buffered rows exactly once',()=>{
  const f=largeFixture(6000),value=f.bridge.execRawScoped('http.exam','x');
  assert(!Array.isArray(value[1]));assert.equal(f.calls,1);assert.equal(f.read,5001);assert.equal(f.ledger.snapshot().series['http.exam'].partialCursors,1);
  assert.deepEqual(Array.from(value[1]),f.rows);assert.equal(f.calls,1);
  const row=f.ledger.snapshot().series['http.exam'];assert.equal(row.rowsRead,6000);assert.equal(row.partialCursors,0);
});
test('byte budget streams large BLOB rows without a second SQL statement',()=>{
  const f=largeFixture(40,65536),value=f.bridge.execRawScoped('http.exam','x');
  assert(!Array.isArray(value[1]));assert(f.read>0&&f.read<40);assert.equal(f.calls,1);
  assert.deepEqual(Array.from(value[1]),f.rows);assert.equal(f.calls,1);
  assert.equal(f.ledger.snapshot().series['http.exam'].rowsRead,40);assert.equal(f.ledger.snapshot().series['http.exam'].partialCursors,0);
});
test('streaming tail failure preserves original error and partial observation',()=>{
  const f=largeFixture(6000,0,5001),value=f.bridge.execRawScoped('http.exam','x');
  assert.throws(()=>Array.from(value[1]),error=>error===f.error);assert.equal(f.calls,1);
  const row=f.ledger.snapshot().series['http.exam'];assert.equal(row.rowsRead,5001);assert.equal(row.consumeErrors,1);assert.equal(row.partialCursors,1);
});
test('streaming tail from an old epoch cannot alter a new measurement',()=>{
  const f=largeFixture(6000),value=f.bridge.execRawScoped('http.exam','x');f.ledger.reset(2);
  assert.deepEqual(Array.from(value[1]),f.rows);assert.equal(f.calls,1);assert.deepEqual(f.ledger.snapshot().series,{});
});
test('bound complete reader resolves category before SQL and forwards arguments once',()=>{
  const ledger=createLedger(labels,256,1);let calls=0;
  const root={exec(...args){calls++;assert.deepEqual(args,['synthetic SQL',7]);return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw([[7]]);}};}};
  const bound=createBulkSqlBridge(root,ledger).forLabel('http.exam');assert.equal(calls,0);
  assert.deepEqual(bound.execRaw('synthetic SQL',7),[['n'],[[7]]]);assert.equal(calls,1);
  assert.equal(ledger.snapshot().series['http.exam'].rowsRead,1);
});
test('bound complete reader sanitizes unknown category and preserves original SQL error',()=>{
  const ledger=createLedger(labels,256,1),error=Error('original error');let calls=0;
  const bound=createBulkSqlBridge({exec(){calls++;throw error;}},ledger).forLabel('synthetic-secret-label');
  assert.equal(calls,0);assert.throws(()=>bound.execRaw('x'),e=>e===error);assert.equal(calls,1);
  assert.equal(ledger.snapshot().series.unscoped.fastExecErrors,1);assert(!JSON.stringify(ledger.snapshot()).includes('synthetic-secret-label'));
});
test('bound large reader keeps same cursor tail and epoch isolation',()=>{
  const f=largeFixture(6000),bound=f.bridge.forLabel('http.exam'),value=bound.execRaw('x');f.ledger.reset(2);
  assert.deepEqual(Array.from(value[1]),f.rows);assert.equal(f.calls,1);assert.deepEqual(f.ledger.snapshot().series,{});
});
test('disabled bound reader does not inspect stats',()=>{
  let calls=0;const bound=createBulkSqlBridge({exec(){calls++;return{columnNames:['n'],get rowsRead(){throw Error('stats');},get rowsWritten(){throw Error('stats');},raw(){return arrayRaw([[1]]);}};}}).forLabel('http.exam');
  assert.deepEqual(bound.execRaw('x')[1],[[1]]);assert.equal(calls,1);
});

test('bound scalar recorder reuses one counter row across many statements',()=>{
  const ledger=createLedger(labels,256,1);let calls=0,lookups=0;
  const get=ledger.totals.get.bind(ledger.totals);ledger.totals.get=(key)=>{lookups++;return get(key);};
  const bound=createBulkSqlBridge({exec(){calls++;return{columnNames:['n'],rowsRead:2,rowsWritten:0,raw(){return arrayRaw([[1]]);}};}},ledger).forLabel('http.exam');
  assert.equal(calls,0);assert.equal(ledger.totals.size,0);
  for(let i=0;i<100;i++)assert.deepEqual(bound.execRaw('private SQL')[1],[[1]]);
  assert.equal(calls,100);assert.equal(lookups,1);assert.equal(ledger.snapshot().series['http.exam'].rowsRead,200);
});
test('same bound recorder refreshes its row after a reset',()=>{
  const ledger=createLedger(labels,256,1);let calls=0;
  const bound=createBulkSqlBridge({exec(){calls++;return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw([[1]]);}};}},ledger).forLabel('http.exam');
  bound.execRaw('x');const prior=ledger.totals.get('http.exam');ledger.reset(2);bound.execRaw('x');
  assert.equal(calls,2);assert.notEqual(ledger.totals.get('http.exam'),prior);assert.equal(prior.rowsRead,1);assert.equal(ledger.snapshot().series['http.exam'].rowsRead,1);
});
test('creating bound scalar categories changes no counters or SQL',()=>{
  const ledger=createLedger(labels,256,1);let calls=0;const bridge=createBulkSqlBridge({exec(){calls++;throw Error('unreachable');}},ledger);
  bridge.forLabel('http.exam');bridge.forLabel('private-profile-token');assert.equal(calls,0);assert.deepEqual(ledger.snapshot().series,{});
});
test('bound scalar overflow stays bounded for each attempted observation',()=>{
  const ledger=createLedger(labels,1,1),root={exec(){return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw([[1]]);}};}},bridge=createBulkSqlBridge(root,ledger);
  const a=bridge.forLabel('http.exam'),b=bridge.forLabel('job.history');a.execRaw('x');b.execRaw('x');b.execRaw('x');
  assert.equal(ledger.totals.size,1);assert.equal(ledger.dropped,2);assert.equal(ledger.snapshot().series['http.exam'].rowsRead,1);
  ledger.reset(2);b.execRaw('x');assert.equal(ledger.dropped,0);assert.equal(ledger.snapshot().series['job.history'].rowsRead,1);
});
test('bound scalar map failure preserves rows and never retries SQL',()=>{
  const ledger=createLedger(labels,256,1);let calls=0;ledger.totals.get=()=>{throw Error('counter map');};
  const bound=createBulkSqlBridge({exec(){calls++;return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw([[1]]);}};}},ledger).forLabel('http.exam');
  assert.deepEqual(bound.execRaw('private SQL')[1],[[1]]);assert.equal(calls,1);assert.equal(ledger.loss,true);
});
test('bound scalar row failure cannot replace a successful SQL result',()=>{
  const ledger=createLedger(labels,256,1),value={rowsWritten:0,partialCursors:0,unknownRows:0,consumeErrors:0};let calls=0;
  Object.defineProperty(value,'rowsRead',{enumerable:true,get(){return 0;},set(){throw Error('counter row');}});ledger.totals.set('http.exam',value);
  const bound=createBulkSqlBridge({exec(){calls++;return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw([[1]]);}};}},ledger).forLabel('http.exam');
  assert.deepEqual(bound.execRaw('x')[1],[[1]]);assert.equal(calls,1);assert.equal(ledger.loss,true);
});
test('bound scalar streaming failure records one original cursor',()=>{
  const f=largeFixture(6000,0,5001),value=f.bridge.forLabel('http.exam').execRaw('x');
  assert.throws(()=>Array.from(value[1]),e=>e===f.error);assert.equal(f.calls,1);
  const r=f.ledger.snapshot().series['http.exam'];assert.equal(r.rowsRead,5001);assert.equal(r.partialCursors,1);assert.equal(r.consumeErrors,1);
});
test('bound scalar unknown final statistics preserve fully consumed data',()=>{
  const ledger=createLedger(labels,256,1);let calls=0;
  const bound=createBulkSqlBridge({exec(){calls++;return{columnNames:['n'],rowsRead:NaN,rowsWritten:0,raw(){return arrayRaw([[1]]);}};}},ledger).forLabel('http.exam');
  assert.deepEqual(bound.execRaw('x')[1],[[1]]);assert.equal(calls,1);const r=ledger.snapshot().series['http.exam'];assert.equal(r.unknownRows,1);assert.equal(r.partialCursors,0);
});
test('bound scalar validates a fixed category once without keeping private labels',()=>{
  const ledger=createLedger(labels,256,1);let validations=0;const has=ledger.labels.has.bind(ledger.labels);ledger.labels.has=(label)=>{validations++;return has(label);};
  const bound=createBulkSqlBridge({exec(){return{columnNames:['n'],rowsRead:1,rowsWritten:0,raw(){return arrayRaw([[1]]);}};}},ledger).forLabel('private-profile-token');
  for(let i=0;i<100;i++)bound.execRaw('private SQL','private bind');
  assert.equal(validations,1);assert.equal(ledger.snapshot().series.unscoped.rowsRead,100);assert(!JSON.stringify(ledger.snapshot()).includes('private'));
});
test('bound scalar zero-row SQL and SQL failure share accurate error semantics',()=>{
  const ledger=createLedger(labels,256,1),error=Error('native original');let calls=0;
  const bound=createBulkSqlBridge({exec(sql){calls++;if(sql==='bad')throw error;return{columnNames:['n'],rowsRead:0,rowsWritten:0,raw(){return arrayRaw([]);}};}},ledger).forLabel('http.exam');
  assert.deepEqual(bound.execRaw('empty')[1],[]);assert.throws(()=>bound.execRaw('bad'),e=>e===error);assert.equal(calls,2);
  const r=ledger.snapshot().series['http.exam'];assert.equal(r.rowsRead,0);assert.equal(r.fastExecErrors,1);assert.equal(r.unknownRows,1);assert.equal(r.consumeErrors,0);assert.equal(r.partialCursors,0);
});

console.log(JSON.stringify({passed:true,tests,syntheticOnly:true}));
