import assert from 'node:assert/strict';
import {createLedger,createSqlBridge} from './cursor_stats.mjs';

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
console.log(JSON.stringify({passed:true,tests,syntheticOnly:true}));
