"""Per-request compensation and persistence for explicitly changed Arena rooms.

Arena calls before_change before nested gameplay mutations. The root maps
capture additions/removals without copying or changing room object identity.
No questions, tokens, room identifiers or payloads enter SQL telemetry.
"""
import copy,json

MISSING=object()

class RoomMap(dict):
    def __init__(self,owner,bucket,values=()):
        self.owner,self.bucket=owner,bucket
        dict.__init__(self,values)
    def before(self,key):self.owner.remember_room(self.bucket,key)
    def __setitem__(self,key,value):
        self.before(key);dict.__setitem__(self,key,value)
    def __delitem__(self,key):
        self.before(key);dict.__delitem__(self,key)
    def pop(self,key,*default):
        if len(default)>1:raise TypeError('pop expected at most two arguments')
        if key in self:self.before(key)
        return dict.pop(self,key,*default)
    def popitem(self):
        if not self:return dict.popitem(self)
        key=next(reversed(self));self.before(key);return dict.popitem(self)
    def clear(self):
        for key in list(self):self.before(key)
        dict.clear(self)
    def update(self,*args,**kwargs):
        for key,value in dict(*args,**kwargs).items():self[key]=value
    def setdefault(self,key,default=None):
        if key not in self:self[key]=default
        return self[key]
    def __ior__(self,other):self.update(other);return self
    def __deepcopy__(self,memo):
        # Diagnostic/legacy checkpoints contain data, never owner callbacks.
        return {copy.deepcopy(k,memo):copy.deepcopy(v,memo)for k,v in self.items()}


class RoomJournal:
    def __init__(self,owner,parent=None):
        self.owner=owner;self.parent=parent;self.before={};self.persisted={};self.versions={};self.changed=set()
        owner._active_room_journals.add(self)
    def remember(self,bucket,key):
        identity=(bucket,key)
        if identity in self.before:return
        room=getattr(self.owner.arena,bucket).get(key,MISSING)
        self.before[identity]=MISSING if room is MISSING else copy.deepcopy(room)
        self.persisted[identity]=self.owner._persisted_rooms.get(identity,MISSING)
        self.versions[identity]=self.owner._room_versions.get(identity,0)
    def changes(self):
        changes=[]
        for identity,old in self.before.items():
            bucket,key=identity;current=getattr(self.owner.arena,bucket).get(key,MISSING)
            if(old is MISSING)!=(current is MISSING)or old is not MISSING and current!=old:
                changes.append(identity)
        return changes
    def persist(self):
        # Only touched rooms are serialized or compared. No map-wide walk.
        self.changed=set(self.changes())
        for bucket,key in sorted(self.changed):
            identity=(bucket,key);room=getattr(self.owner.arena,bucket).get(key,MISSING)
            previous=self.owner._persisted_rooms.get(identity,MISSING)
            if room is MISSING:
                if previous is not MISSING:
                    self.owner.storage.sql.exec('DELETE FROM cloudflare_arena_rooms WHERE bucket=? AND room_key=?',bucket,key)
                    self.owner._persisted_rooms.pop(identity,None)
                continue
            payload=json.dumps(room,ensure_ascii=False,separators=(',',':'),allow_nan=False)
            if previous!=payload:
                self.owner.storage.sql.exec('INSERT INTO cloudflare_arena_rooms VALUES (?,?,?) '
                    'ON CONFLICT(bucket,room_key) DO UPDATE SET payload=excluded.payload',bucket,key,payload)
                self.owner._persisted_rooms[identity]=payload
    def commit(self):
        for identity in self.changed:
            self.owner._room_versions[identity]=self.owner._room_versions.get(identity,0)+1
    def rollback(self):
        for identity,room in self.before.items():
            # A later independently committed segment owns its current value.
            if self.owner._room_versions.get(identity,0)!=self.versions[identity]:continue
            bucket,key=identity;target=getattr(self.owner.arena,bucket)
            if room is MISSING:dict.pop(target,key,None)
            else:dict.__setitem__(target,key,room)
            payload=self.persisted[identity]
            if payload is MISSING:self.owner._persisted_rooms.pop(identity,None)
            else:self.owner._persisted_rooms[identity]=payload
    def close(self):
        self.owner._active_room_journals.discard(self)
        needed={key for journal in self.owner._active_room_journals for key in journal.before}
        self.owner._room_versions={k:v for k,v in self.owner._room_versions.items()if k in needed}
        self.before.clear();self.persisted.clear();self.versions.clear();self.changed.clear()
