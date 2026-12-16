"""Revision-bound public source annotations; no student state or shuffled options."""
from collections import OrderedDict
from threading import RLock
import json
from .practice_inventory_cache import _key

_cache=OrderedDict();_lock=RLock();LIMIT=16384
# The full SGK cohort spans more than4,096 versions and two render modes.
# Bound public serialized annotations by count and UTF-8 bytes.
MAX_BYTES=32*1024*1024
_bytes=0

class Snapshot:
    def __init__(self,db,identities=()):self.db=db;self.key=_key(db,0);self.identities=tuple(identities);self.source=None
    def apply(self,vid,question,submitted=False):
        global _bytes
        key=(*self.key,vid,bool(submitted)) if self.key else None
        with _lock:
            cached=_cache.get(key) if key else None
            if cached is None:
                from .curriculum_samples import annotate as sample
                from .sgk_free_bank import annotate as sgk
                from .cdnc_bank import annotate as cdnc
                if self.source is None:
                    from .question_source_batch import SourceBatch
                    self.source=SourceBatch(self.db,self.identities)if self.identities and self.db.in_transaction else self.db
                values={};sample(self.source,vid,values,submitted=submitted);sgk(self.source,vid,values,submitted=submitted);cdnc(self.source,vid,values,submitted=submitted)
                encoded=json.dumps(values,ensure_ascii=False,separators=(',',':'))
                size=len(encoded.encode('utf-8'))
                if key and size<=MAX_BYTES:
                    _cache[key]=(encoded,size);_bytes+=size
                    while len(_cache)>LIMIT or _bytes>MAX_BYTES:
                        _,(_,removed)=_cache.popitem(last=False);_bytes-=removed
            else:
                encoded=cached[0];_cache.move_to_end(key)
        question.update(json.loads(encoded))
        # Cached annotations are source-bound; the option order belongs to each exam.
        from .sgk_free_bank import align_question_options
        align_question_options(question)
