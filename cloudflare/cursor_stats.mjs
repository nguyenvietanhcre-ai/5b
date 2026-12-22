// Per-DO scalar ledger. Never holds cursors, rows, SQL text or bind values.
const fields=['rowsRead','rowsWritten','partialCursors','unknownRows','consumeErrors'];
function record(ledger,epoch,label,counts){
  if(epoch!==ledger.epoch)return;
  try{ledger.add(epoch,label,counts);}catch{ledger.loss=true;}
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
  install(cursor);sample(false);return cursor;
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
