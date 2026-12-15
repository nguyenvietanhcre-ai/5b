import tempfile
import unittest
import time
import sqlite3
from contextlib import contextmanager
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from backend import platform_api as api
from backend.database import initialize
from backend.arena import Arena
from backend.game_read_pool import GameWritePool,GameReadPool
import test_platform_api as fixtures


class DuelIdleWritesTests(unittest.TestCase):
    def started(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        path=Path(temp.name)/'qa.sqlite3';initialize(path);api.seed_catalog(path)
        pool=GameWritePool(path);self.addCleanup(pool.close)
        reads=GameReadPool(path);self.addCleanup(reads.close)
        self.server=SimpleNamespace(database_path=path,review_upgrades=True,arena=Arena(),game_writes=pool,capacity_writes=pool,capacity_reads=reads)
        first,*_=fixtures.PlatformTests.user(self);second,*_=fixtures.PlatformTests.user(self)
        room=first.call('arena',{'action':'create','scope':'weekly','public':False})
        peer=second.call('arena',{'action':'join','code':room['code']})
        first.call('arena',{'action':'accept',**room});self.server.arena.rooms[room['code']]['readyAt']=0
        first.call('arena',{'action':'state',**room})
        return path,pool,first,second,room,peer
    def test_repeated_active_state_keeps_database_unchanged(self):
        path,pool,first,second,room,peer=self.started()
        with api.connect(pool,True)as db:
            session=api.read_session(first,db);before=db.total_changes
            for _ in range(5):
                result=api.arena_request(first,db,session,{'action':'state','code':room['code'],'token':room['token']})
                self.assertEqual(result['status'],'playing')
            self.assertEqual(db.total_changes,before,'Idle snapshots must not rewrite duel rows')
    def test_read_snapshot_matches_writer_projection_without_requesting_writer(self):
        from backend import arena_snapshot
        path,pool,first,second,room,peer=self.started();body={'action':'state','code':room['code'],'token':room['token']};real=api.connect
        with patch('backend.arena.time.time',return_value=time.time()):
            with real(pool,True) as db:expected=api.arena_request(first,db,api.read_session(first,db),body)
            @contextmanager
            def readonly(path,write=False):
                self.assertFalse(write)
                with real(path,write) as db:
                    self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],1)
                    yield db
            with patch.object(api,'connect',readonly):actual=arena_snapshot.read(first,body)
            self.assertIsNotNone(actual);self.assertEqual(actual,(expected,200))
    def test_due_timer_and_unsettled_other_room_fall_back_without_mutating_ram(self):
        from backend import arena_snapshot
        path,pool,first,second,room,peer=self.started();body={'action':'state','code':room['code'],'token':room['token']}
        active=self.server.arena.rooms[room['code']];active['deadline']=0;before=self.server.arena.checkpoint()
        self.assertIsNone(arena_snapshot.read(first,body));self.assertEqual(self.server.arena.checkpoint(),before)
        self.assertTrue(first.call('arena',body)['battle']['resolved'])
        other=self.server.arena.checkpoint()['rooms'][room['code']];other.update(id='unsettled-fixture',code='OTHER1',status='finished');self.server.arena.rooms['OTHER1']=other
        before=self.server.arena.checkpoint();self.assertIsNone(arena_snapshot.read(first,body));self.assertEqual(self.server.arena.checkpoint(),before)
    def test_wrong_csrf_and_revoked_membership_cannot_renew_presence(self):
        from backend import arena_snapshot
        path,pool,first,second,room,peer=self.started();body={'action':'state','code':room['code'],'token':room['token']};before=self.server.arena.checkpoint()
        first.headers['X-CSRF-Token']='invalid'
        with self.assertRaises(api.APIError) as error:arena_snapshot.read(first,body)
        self.assertEqual(error.exception.status,403);self.assertEqual(self.server.arena.checkpoint(),before)
        first.headers['X-CSRF-Token']=first.csrf
        with api.connect(path,True) as db:db.execute('UPDATE arena_members SET revoked_at=? WHERE room_id=?',(api.stamp(),self.server.arena.rooms[room['code']]['id']))
        with self.assertRaises(api.APIError) as error:arena_snapshot.read(first,body)
        self.assertEqual(error.exception.status,403);self.assertEqual(self.server.arena.checkpoint(),before)
    def test_capability_is_rechecked_after_snapshot_before_returning_private_state(self):
        from backend import arena_snapshot
        path,pool,first,second,room,peer=self.started();body={'action':'state','code':room['code'],'token':room['token']};real=arena_snapshot.reader;calls=0
        with api.connect(path) as db:aid=api.read_session(first,db)['account_id']
        @contextmanager
        def revoke(handler):
            nonlocal calls
            calls+=1
            with real(handler) as db:yield db
            if calls==1:
                with api.connect(path,True) as db:db.execute('DELETE FROM auth_sessions WHERE account_id=?',(aid,))
        with patch.object(arena_snapshot,'reader',revoke):
            with self.assertRaises(api.APIError) as error:arena_snapshot.read(first,body)
        self.assertEqual(error.exception.status,401);self.assertEqual(calls,2)
    def test_existing_room_uses_trusted_pinned_stats_without_scanning_outcome_history(self):
        path,pool,first,second,room,peer=self.started();body={'action':'state','code':room['code'],'token':room['token'],'stats':{'xp':999999999,'wins':999999999}}
        stats=dict(self.server.arena.rooms[room['code']]['players'][room['token']]['stats'])
        def guard(action,table,column,*_):
            return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_READ and table=='duel_players' and column=='outcome' else sqlite3.SQLITE_OK
        with api.connect(pool,True) as db:
            session=api.read_session(first,db);db.set_authorizer(guard)
            try:result=api.arena_request(first,db,session,body)
            finally:db.set_authorizer(None)
        self.assertEqual(result['status'],'playing');self.assertEqual(self.server.arena.rooms[room['code']]['players'][room['token']]['stats'],stats)
