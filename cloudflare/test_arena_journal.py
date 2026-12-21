"""Room journal compensation with the original adapter invariants enabled."""
import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
import test_storage as original
import sqlite_storage as storage
from backend.arena import Arena
from backend.platform_api import APIError

class JournalInvariants(original.StorageTests):
 def setUp(self):
  super().setUp();self.database.enable_room_journal()
 def tearDown(self):
  self.assertFalse(self.database._active_room_journals)
  self.assertFalse(self.database._room_versions)
  super().tearDown()

class JournalCases(JournalInvariants):
 def fixture(self,count=5):
  def create():
   with self.database.connect(True):
    for n in range(count):self.arena.rooms[str(n)]={'code':str(n),'id':'id-'+str(n),'players':{'a':{'hp':100,'answers':{0:'A'}}},'questions':[{'id':i,'answer':'fake'}for i in range(20)]}
  self.database.run(create)
 def test_no_arena_access_does_not_copy_or_serialize_any_room(self):
  self.fixture(500)
  with patch.object(storage.copy,'deepcopy',side_effect=AssertionError('Unexpected whole-map copy')):
   self.assertEqual(self.database.run(lambda:storage.Connection(self.database).execute('SELECT 9').fetchone()[0]),9)
 def test_one_nested_mutation_persists_exactly_one_room(self):
  self.fixture(500);before=len(self.storage.writes);copied=[];real=copy.deepcopy
  def record(value,*a,**kw):
   if isinstance(value,dict)and 'players'in value:copied.append(value['id'])
   return real(value,*a,**kw)
  def change():
   self.arena._before_room(self.arena.rooms['7']);self.arena.rooms['7']['players']['a']['hp']=80
  with patch.object(storage.copy,'deepcopy',side_effect=record):self.database.run(change)
  self.assertEqual(copied,['id-7'])
  self.assertEqual(sum(s.startswith('INSERT INTO cloudflare_arena_rooms')for s in self.storage.writes[before:]),1)
 def test_nested_mutation_rollback_restores_integer_keys_and_persisted_cache(self):
  self.fixture();before=copy.deepcopy(self.arena.rooms);cache=dict(self.database._persisted_rooms)
  def fail():
   with self.database.connect(True):
    self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['answers'][1]='B'
    raise APIError('synthetic rejection')
  with self.assertRaises(APIError):self.database.run(fail)
  self.assertEqual(self.arena.rooms,before);self.assertEqual(self.database._persisted_rooms,cache)
 def test_nested_atomic_error_rolls_back_only_inner_gameplay(self):
  self.fixture()
  def outer():
   with self.database.connect(True)as db:
    self.arena._before_room(self.arena.rooms['0']);self.arena.rooms['0']['players']['a']['hp']=90
    def inner():
     self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['hp']=1
     raise APIError('inner rejected')
    with self.assertRaises(APIError):db.atomic(inner)
  self.database.run(outer)
  self.assertEqual(self.arena.rooms['0']['players']['a']['hp'],90)
  self.assertEqual(self.arena.rooms['1']['players']['a']['hp'],100)
 def test_external_preflight_other_commit_survives_later_failure(self):
  self.fixture();key=('fake-external',)
  def other():
   self.arena._before_room(self.arena.rooms['2']);self.arena.rooms['2']['players']['a']['hp']=77
  def perform():self.database.run(other);return True
  def request():
   if key not in storage.REQUEST_SCOPE.get().crypto:raise storage.NeedsExternal(key,perform)
   with self.database.connect(True):
    self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['hp']=1
    raise APIError('request rejected')
  with self.assertRaises(APIError):self.database.run(request)
  self.assertEqual(self.arena.rooms['1']['players']['a']['hp'],100)
  self.assertEqual(self.arena.rooms['2']['players']['a']['hp'],77)
 def test_nested_other_commit_same_room_is_not_reverted_by_earlier_journal(self):
  self.fixture()
  def other():
   self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['players']['a']['hp']=77
  def request():
   self.arena._before_room(self.arena.rooms['1'])
   self.database.run(other)
   raise APIError('older request rejected')
  with self.assertRaises(APIError):self.database.run(request)
  self.assertEqual(self.arena.rooms['1']['players']['a']['hp'],77)
 def test_move_to_retired_and_delete_roll_back(self):
  self.fixture();before=copy.deepcopy(self.arena.rooms)
  def fail():
   with self.database.connect(True):
    self.arena.retired['id-1']=self.arena.rooms.pop('1')
    raise APIError('rejected move')
  with self.assertRaises(APIError):self.database.run(fail)
  self.assertEqual(self.arena.rooms,before);self.assertEqual(self.arena.retired,{})
 def test_source_question_mutation_is_compensated_when_declared(self):
  self.fixture()
  def fail():
   self.arena._before_room(self.arena.rooms['1']);self.arena.rooms['1']['questions'][0]['answer']='bad'
   raise APIError('fake source mutation')
  with self.assertRaises(APIError):self.database.run(fail)
  self.assertEqual(self.arena.rooms['1']['questions'][0]['answer'],'fake')


if __name__=='__main__':unittest.main()
