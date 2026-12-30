// Per-DO scalar ledger. Never holds cursors, rows, SQL text or bind values.
const fields=['rowsRead','rowsWritten','partialCursors','unknownRows','consumeErrors'];
function record(ledger,epoch,label,counts){
  if(epoch!==ledger.epoch)return;
  try{ledger.add(epoch,label,counts);}catch{try{ledger.loss=true;}catch{}}
}

class Ledger {
  constructor(labels,limit,epoch) {
    this.labels=new Set(labels);this.limit=Math.max(1,Math.min(256,limit));this.reset(epoch);
  }
  reset(epoch) { this.epoch=epoch;this.totals=new Map();this.dropped=0;this.loss=false; }
  add(epoch,label,counts) {
    if(epoch!==this.epoch)return;
    label=this.labels.has(label)?label:'unscoped';
    let row=this.totals.get(label);
    if(!row) {
      if(this.totals.size>=this.limit){this.dropped++;return;}
      row=Object.fromEntries(fields.map(name=>[name,0]));this.totals.set(label,row);
    }
    for(const field of fields)if(counts[field])row[field]+=counts[field];
    // Ordinary cursors count SQL failures in Python. Complete-result reads
    // report theirs separately; this internal key is absent when unused.
    if(counts.fastExecErrors)row.fastExecErrors=(row.fastExecErrors||0)+counts.fastExecErrors;
  }
  snapshot() {
    return {dropped:this.dropped,loss:this.loss,series:Object.fromEntries(Array.from(this.totals,([label,row])=>[label,{...row}]))};
  }
}

// Observation closures belong to the original caller-owned cursor. The ledger
// retains only scalar aggregates; it cannot keep a cursor, row, SQL or bind alive.
// Native cursor identity and the SDK's normal conversion path are preserved.
function observe(cursor,ledger,label) {
  const epoch=ledger.epoch;
  let read=0,written=0,partial=true,unknown=false,depth=0;
  record(ledger,epoch,label,{partialCursors:1});
  function sample(complete,error=false) {
    if(epoch!==ledger.epoch)return;
    const counts={};
    if(error)counts.consumeErrors=1;
    try {
      const r=cursor.rowsRead,w=cursor.rowsWritten;
      if(!Number.isSafeInteger(r)||r<read||!Number.isSafeInteger(w)||w<written)
        throw new TypeError('Invalid cursor statistics');
      counts.rowsRead=r-read;counts.rowsWritten=w-written;read=r;written=w;
    }catch{if(!unknown){unknown=true;counts.unknownRows=1;}}
    if(complete&&partial){partial=false;counts.partialCursors=-1;}
    record(ledger,epoch,label,counts);
  }
  function unsupported(){
    if(!unknown){unknown=true;record(ledger,epoch,label,{unknownRows:1});}
  }
  function install(target,raw=false) {
    const names=raw?['next','toArray']:['next','toArray','one','raw'];
    const previous=[];
    try {
      for(const name of names) {
        const method=target[name];if(typeof method!=='function')continue;
        previous.push([name,Object.getOwnPropertyDescriptor(target,name)]);
        Object.defineProperty(target,name,{configurable:true,writable:true,enumerable:false,value:function(...args){
          const outer=depth++===0;
          try {
            const value=Reflect.apply(method,target,args);
            if(name==='raw')install(value,true);
            if(outer)sample(name==='toArray'||name==='one'||name==='next'&&value.done===true);
            return value;
          }catch(error){if(outer)sample(false,true);throw error;}
          finally{depth--;}
        }});
      }
      if(!previous.length)unsupported();
    }catch{
      // A sealed cursor or failed descriptor must not change business behavior.
      // Undo every own-property change and never re-execute/consume the query.
      for(const[name,descriptor]of previous) {
        try{if(descriptor)Object.defineProperty(target,name,descriptor);else delete target[name];}
        catch{ledger.loss=true;}
      }
      unsupported();
    }
  }
  // A zero-column statement cannot yield rows: scheduler DML/DDL is already
  // executed. Mark that observation complete without consuming or replacing
  // the caller's cursor. SELECT/RETURNING cursors retain normal lazy tracking.
  install(cursor);sample(cursor.columnNames?.length===0);return cursor;
}

class SqlBridge {
  #sql;#ledger;#label='unscoped';
  constructor(sql,ledger){this.#sql=sql;this.#ledger=ledger;}
  selectLabel(label){this.#label=this.#ledger.labels.has(label)?label:'unscoped';}
  exec(...args){return this.execScoped(this.#label,...args);}
  execScoped(label,...args){
    // Label and query cross Python->JS together. The native SQL receives only
    // the original statement/binds, exactly once, before any observer setup.
    const cursor=this.#sql.exec(...args);
    try{
      label=this.#ledger.labels.has(label)?label:'unscoped';
      return observe(cursor,this.#ledger,label);
    }catch{record(this.#ledger,this.#ledger.epoch,label,{unknownRows:1});return cursor;}
  }
}

export function createLedger(labels,limit,epoch){return new Ledger(labels,limit,epoch);}
export function createSqlBridge(sql,ledger){return new SqlBridge(sql,ledger);}

// The adapter already consumes every row. Small results cross the SDK once;
// large results continue the same caller-owned cursor with a bounded prefix.
const bulkRows=5000,bulkBytes=2*1024*1024;
function rowBytes(row){
  let size=64+row.length*8;
  for(const value of row){
    if(typeof value==='string')size+=32+4*value.length;
    else if(value instanceof ArrayBuffer||ArrayBuffer.isView(value))size+=32+value.byteLength;
    else if(value===null||typeof value==='number'||typeof value==='bigint'||typeof value==='boolean')size+=16;
    else return Infinity;
  }
  return size;
}
class BufferedRawRows {
  #prefix;#index=0;#raw;#sample;#done=false;
  constructor(prefix,raw,sample){this.#prefix=prefix;this.#raw=raw;this.#sample=sample;}
  [Symbol.iterator](){return this;}
  next(){
    if(this.#index<this.#prefix.length){
      const value=this.#prefix[this.#index];this.#prefix[this.#index++]=null;
      return{done:false,value};
    }
    if(this.#done)return{done:true};
    try{
      const value=this.#raw.next();this.#done=value.done===true;
      this.#sample(this.#done);return value;
    }catch(error){this.#sample(false,true);throw error;}
  }
}
// A bound recorder holds scalar counters only. No per-SQL counts object,
// label validation, map lookup or field iterator is needed after first use.
function emitScalars(ledger,notify,epoch,r,w,p,u,c,e){
  if(!ledger||!notify)return;
  try{notify(epoch,r,w,p,u,c,e);}
  catch{try{ledger.loss=true;}catch{}}
}
function scalarRecorder(ledger,label){
  let row=null,rowEpoch;
  return(epoch,read=0,written=0,partial=0,unknown=0,consume=0,fastError=0)=>{
    try{
      if(epoch!==ledger.epoch)return;
      if(rowEpoch!==epoch||row===null){
        row=ledger.totals.get(label);rowEpoch=epoch;
        if(!row){
          if(ledger.totals.size>=ledger.limit){row=null;ledger.dropped++;return;}
          row=Object.fromEntries(fields.map(name=>[name,0]));ledger.totals.set(label,row);
        }
      }
      if(read)row.rowsRead+=read;
      if(written)row.rowsWritten+=written;
      if(partial)row.partialCursors+=partial;
      if(unknown)row.unknownRows+=unknown;
      if(consume)row.consumeErrors+=consume;
      if(fastError)row.fastExecErrors=(row.fastExecErrors||0)+fastError;
    }catch{row=null;try{ledger.loss=true;}catch{}}
  };
}
class BulkSqlBridge {
  #sql;#ledger;
  constructor(sql,ledger=null){this.#sql=sql;this.#ledger=ledger;}
  forLabel(label){
    let fixed=null;
    if(this.#ledger){
      try{fixed=this.#ledger.labels.has(label)?label:'unscoped';}
      catch{fixed='unscoped';try{this.#ledger.loss=true;}catch{}}
    }
    const notify=this.#ledger?scalarRecorder(this.#ledger,fixed):null;
    return{execRaw:(...args)=>this.#read(notify,...args)};
  }
  execRawScoped(label,...args){
    let ledger=this.#ledger,notify=null;
    if(ledger){
      try{
        label=ledger.labels.has(label)?label:'unscoped';
        notify=(epoch,read,written,partial,unknown,consume,fastError)=>record(ledger,epoch,label,
          {rowsRead:read,rowsWritten:written,partialCursors:partial,unknownRows:unknown,consumeErrors:consume,fastExecErrors:fastError});
      }catch{try{ledger.loss=true;}catch{}}
    }
    return this.#read(notify,...args);
  }
  #read(notify,...args){
    let ledger=this.#ledger,epoch;
    if(ledger){
      try{epoch=ledger.epoch;}
      catch{try{ledger.loss=true;}catch{}ledger=null;}
    }
    let cursor;
    try{cursor=this.#sql.exec(...args);}
    catch(error){emitScalars(ledger,notify,epoch,0,0,0,1,0,1);throw error;}
    let read=0,written=0,partial=false,unknown=false;
    const sample=(complete,error=false)=>{
      if(!ledger||!notify)return;
      try{if(epoch!==ledger.epoch)return;}
      catch{try{ledger.loss=true;}catch{}return;}
      let dr=0,dw=0,dp=0,du=0;
      if(!complete&&!partial){partial=true;dp=1;}
      if(complete&&partial){partial=false;dp=-1;}
      try{
        const r=cursor.rowsRead,w=cursor.rowsWritten;
        if(!Number.isSafeInteger(r)||r<read||!Number.isSafeInteger(w)||w<written)
          throw new TypeError('Invalid cursor statistics');
        dr=r-read;dw=w-written;read=r;written=w;
      }catch{if(!unknown){unknown=true;du=1;}}
      emitScalars(ledger,notify,epoch,dr,dw,dp,du,error?1:0,0);
    };
    let names,rows=[],raw,bytes=0;
    try{
      names=cursor.columnNames;raw=cursor.raw();
      while(true){
        const value=raw.next();
        if(value.done)break;
        rows.push(value.value);bytes+=rowBytes(value.value);
        if(rows.length>bulkRows||bytes>bulkBytes){
          sample(false);
          return[names,new BufferedRawRows(rows,raw,sample)];
        }
      }
    }catch(error){sample(false,true);throw error;}
    sample(true);return[names,rows];
  }
}
export function createBulkSqlBridge(sql,ledger=null){return new BulkSqlBridge(sql,ledger);}
