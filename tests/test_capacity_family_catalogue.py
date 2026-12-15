import unittest
from unittest.mock import patch
from datetime import timedelta
import test_practice_unlocks_v2 as fixtures
from backend import platform_api as api, family_accounts as family, family_cart
from backend.game_read_pool import GameReadPool


class FamilyCatalogueCapacityTests(unittest.TestCase):
    def setUp(self):
        fixtures.PracticeUnlockTests.setUp(self)
        with api.connect(self.path,True) as db:
            password=db.execute('SELECT password_hash FROM accounts WHERE id=?',(self.session['account_id'],)).fetchone()[0]
            fid=db.execute("INSERT INTO family_accounts(email,password_hash,registration_key,registration_digest,created_at) VALUES('cart-capacity@example.invalid',?,'cart-capacity','fixture',?)",(password,api.stamp())).lastrowid
            db.execute('INSERT INTO family_parent_profiles VALUES(?,?,?,?)',(fid,'Phụ huynh','self_declared',api.stamp()))
            db.execute('INSERT INTO family_children(student_id,family_id,declared_grade,grade_academic_year,actual_birth_year,request_key,request_digest,created_at) VALUES(?,?,?,?,?,?,?,?)',(self.session['student_id'],fid,5,api.academic()[0],self.session['birth_year'],'cart-child','fixture',api.stamp()))
            account=db.execute('SELECT * FROM family_accounts WHERE id=?',(fid,)).fetchone()
            device=family._new_device(self.client,db,account)
            device=family._rotate(self.client,db,device,'parent_full',self.session['student_id'],password_verified=True)
            self.device=device['id']
            self.client.headers['Cookie']=self.client.api_headers.pop('Set-Cookie').split(';')[0]
            self.client.headers['X-Family-Context']=device['context']
        self.pool=GameReadPool(self.path,size=1);self.addCleanup(self.pool.close)
        self.client.server.capacity_reads=self.pool
        self.client.path='/api/family/cart/catalog'

    def request(self):return family.request(self.client,'GET',self.client.path)[0]

    def test_same_catalogue_as_legacy_but_scan_holds_no_writer(self):
        with api.connect(self.path,True) as db:
            expected=family_cart._catalogue(db,family._row(self.client,db),None)
        original=family_cart._catalogue
        def scan(db,row,pilot):
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],1)
            # This writer must commit while the read snapshot is still open.
            with api.connect(self.path,True) as writer:
                writer.execute('UPDATE family_devices SET last_seen_at=last_seen_at WHERE id=?',(self.device,))
            return original(db,row,pilot)
        with patch.object(family_cart,'_catalogue',side_effect=scan):
            self.assertEqual(self.request(),expected)

    def test_revoke_during_source_scan_rejects_catalogue(self):
        original=family_cart._catalogue
        def scan(db,row,pilot):
            result=original(db,row,pilot)
            with api.connect(self.path,True) as writer:
                writer.execute('UPDATE family_devices SET revoked_at=? WHERE id=?',(api.stamp(),self.device))
            return result
        with patch.object(family_cart,'_catalogue',side_effect=scan),self.assertRaises(api.APIError) as e:
            self.request()
        self.assertEqual(e.exception.status,401)

    def test_tier_change_during_source_scan_rejects_old_product_rights(self):
        original=family_cart._catalogue
        def scan(db,row,pilot):
            result=original(db,row,pilot)
            with api.connect(self.path,True) as writer:
                writer.execute('UPDATE accounts SET vip_plus_expires_at=? WHERE id=?',(api.stamp(api.now()+timedelta(days=30)),self.session['account_id']))
            return result
        with patch.object(family_cart,'_catalogue',side_effect=scan),self.assertRaises(api.APIError) as e:
            self.request()
        self.assertEqual(e.exception.status,403)

    def test_source_withdrawal_during_scan_rejects_old_catalogue(self):
        original=family_cart._catalogue
        def scan(db,row,pilot):
            result=original(db,row,pilot)
            with api.connect(self.path,True) as writer:
                writer.execute("UPDATE question_versions SET status='draft' WHERE id=(SELECT min(id) FROM question_versions)")
            return result
        with patch.object(family_cart,'_catalogue',side_effect=scan),self.assertRaises(api.APIError) as e:
            self.request()
        self.assertEqual(e.exception.status,403)

    def test_context_and_child_only_device_cannot_access_parent_catalogue(self):
        self.client.headers['X-Family-Context']='invalid'
        with self.assertRaises(api.APIError) as e:self.request()
        self.assertEqual(e.exception.status,403)
        with api.connect(self.path,True) as db:
            row=family._row(self.client,db)
            self.client.headers['X-Family-Context']=row['context']
            db.execute('UPDATE family_devices SET allowed_student_id=? WHERE id=?',(self.session['student_id'],self.device))
        with self.assertRaises(api.APIError) as e:self.request()
        self.assertEqual(e.exception.status,403)

    def test_only_exact_get_catalogue_is_allowed_on_stateless_worker(self):
        from backend.capacity_worker import eligible,dispatch
        self.assertTrue(eligible('/api/family/cart/catalog'))
        self.assertFalse(eligible('/api/family/cart/checkout'))
        with self.assertRaises(ValueError):dispatch({'method':'POST','path':'/api/family/cart/catalog'},b'{}')


if __name__=='__main__':unittest.main()
