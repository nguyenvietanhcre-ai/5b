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

class MeteredCursor {
  #cursor;#ledger;#label;#epoch;
  #read=0;#written=0;#partial=true;#unknown=false;
  constructor(cursor,ledger,label) {
    this.#cursor=cursor;this.#ledger=ledger;this.#label=label;this.#epoch=ledger.epoch;
    record(ledger,this.#epoch,label,{partialCursors:1});this.sample(false);
  }
  get columnNames(){return this.#cursor.columnNames;}
  get rowsRead(){return this.#cursor.rowsRead;}
  get rowsWritten(){return this.#cursor.rowsWritten;}
  sample(complete) {
    if(this.#epoch!==this.#ledger.epoch)return;
    try {
      const read=this.#cursor.rowsRead,written=this.#cursor.rowsWritten;
      if(!Number.isSafeInteger(read)||read<this.#read||!Number.isSafeInteger(written)||written<this.#written)
        throw new TypeError('Invalid cursor statistics');
      record(this.#ledger,this.#epoch,this.#label,{rowsRead:read-this.#read,rowsWritten:written-this.#written});
      this.#read=read;this.#written=written;
    }catch{
      if(!this.#unknown){this.#unknown=true;record(this.#ledger,this.#epoch,this.#label,{unknownRows:1});}
    }
    if(complete&&this.#partial){this.#partial=false;record(this.#ledger,this.#epoch,this.#label,{partialCursors:-1});}
  }
  consume(callback,complete) {
    try{
      const value=callback();this.sample(complete?true:value.done===true);return value;
    }catch(error){
      record(this.#ledger,this.#epoch,this.#label,{consumeErrors:1});this.sample(false);throw error;
    }
  }
  next(){return this.consume(()=>this.#cursor.next(),false);}
  toArray(){return this.consume(()=>this.#cursor.toArray(),true);}
  one(){return this.consume(()=>this.#cursor.one(),true);}
  raw(){
    try{return new MeteredRaw(this.#cursor.raw(),this);}
    catch(error){record(this.#ledger,this.#epoch,this.#label,{consumeErrors:1});this.sample(false);throw error;}
  }
  [Symbol.iterator](){return this;}
}

class MeteredRaw {
  #inner;#owner;
  constructor(inner,owner){this.#inner=inner;this.#owner=owner;}
  next(){return this.#owner.consume(()=>this.#inner.next(),false);}
  toArray(){return this.#owner.consume(()=>this.#inner.toArray(),true);}
  [Symbol.iterator](){return this;}
}

class SqlBridge {
  #sql;#ledger;#label='unscoped';
  constructor(sql,ledger){this.#sql=sql;this.#ledger=ledger;}
  selectLabel(label){this.#label=this.#ledger.labels.has(label)?label:'unscoped';}
  exec(...args){
    // Exactly one physical exec, including when telemetry construction fails.
    const cursor=this.#sql.exec(...args);
    try{return new MeteredCursor(cursor,this.#ledger,this.#label);}
    catch{record(this.#ledger,this.#ledger.epoch,this.#label,{unknownRows:1});return cursor;}
  }
}

export function createLedger(labels,limit,epoch){return new Ledger(labels,limit,epoch);}
export function createSqlBridge(sql,ledger){return new SqlBridge(sql,ledger);}
