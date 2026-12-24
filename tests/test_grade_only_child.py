"""Grade-only profiles, legacy birth years, replay and public identity in RAM."""
import secrets
import unittest
from unittest.mock import patch
from backend import family_accounts as family, platform_api as api, staff_api
import test_family_child_limit as fixture


class GradeOnlyChildTests(unittest.TestCase):
    setUp=fixture.FamilyChildLimitTests.setUp
    register=fixture.FamilyChildLimitTests.register
    unlock=fixture.FamilyChildLimitTests.unlock

    def test_every_grade_is_authoritative_and_not_presented_as_birth_year(self):
        for grade in range(1,6):
            with self.subTest(grade=grade):
                c,_=self.register()
                result=c.call('children/add',{'name':'Con QA','grade':grade,'requestKey':secrets.token_hex(16)})
                sid=result['addedChildId'];child=result['children'][0]
                self.assertEqual(child['grade'],grade);self.assertIsNone(child['birthYear'])
                c.call('select',{'childId':sid})
                with api.connect(self.path)as db:
                    row=family._row(c,db);child=family._child(db,row);principal=family._mapped(db,row,child)
                    self.assertEqual(child['birth_year_source'],'grade_anchor')
                    self.assertEqual(api.grade_for_student(db,sid,principal['birth_year']),grade)
                    self.assertIsNone(principal['public_birth_year']);self.assertIsNone(principal['actual_birth_year'])
                    account=staff_api.account_result(db,principal['account_id'])['account']
                    self.assertIsNone(account['birth_year']);self.assertEqual(account['grade_level'],grade)

    def test_invalid_or_missing_grade_has_no_side_effects(self):
        for grade in (None,0,6,True,2.5,'3'):
            body={'name':'Con QA','requestKey':secrets.token_hex(16)}
            if grade is not None:body['grade']=grade
            with self.subTest(grade=grade),api.connect(self.path)as db:
                before=db.execute('SELECT count(*)FROM accounts').fetchone()[0]
                with self.assertRaises(api.APIError):self.client.call('children/add',body)
                self.assertEqual(db.execute('SELECT count(*)FROM accounts').fetchone()[0],before)

    def test_replay_and_grade_mismatch(self):
        body={'name':'Con QA','grade':3,'requestKey':secrets.token_hex(16)}
        first=self.client.call('children/add',body)
        self.assertEqual(self.client.call('children/add',body)['addedChildId'],first['addedChildId'])
        with self.assertRaises(api.APIError)as error:self.client.call('children/add',{**body,'grade':4})
        self.assertEqual(error.exception.status,409)
        year,week=api.academic()
        with patch.object(api,'academic',return_value=(year+1,week)):
            replay=self.client.call('children/add',body)
            self.assertEqual(replay['addedChildId'],first['addedChildId'])
            self.assertEqual(replay['children'][0]['grade'],4)

    def test_legacy_age_and_explicit_birth_remain_provided(self):
        for fields in ({'age':10},{'birthYear':api.academic()[0]-8,'grade':3}):
            with self.subTest(fields=fields):
                c,_=self.register()
                result=c.call('children/add',{'name':'Con QA','requestKey':secrets.token_hex(16),**fields})
                self.assertIsInstance(result['children'][0]['birthYear'],int)
                with api.connect(self.path)as db:
                    row=db.execute('SELECT *FROM family_children WHERE student_id=?',(result['addedChildId'],)).fetchone()
                    self.assertEqual(row['birth_year_source'],'provided')

    def test_staff_edit_keeps_unknown_birth_until_explicitly_supplied(self):
        result=self.client.call('children/add',{'name':'Con QA','grade':4,'requestKey':secrets.token_hex(16)})
        sid=result['addedChildId']
        aid=None
        admin=staff_api.create_first_admin(self.path,'grade-qa-admin','Admin QA','test-admin-password')
        with api.connect(self.path,True)as db:
            aid=db.execute('SELECT account_id FROM students WHERE id=?',(sid,)).fetchone()[0]
            account=staff_api.account_result(db,aid)['account']
            user={'id':admin,'role':'admin'}
            saved=staff_api.save_account(db,user,aid,{'name':'Con QA sửa tên','revision':account['revision']})
            account=staff_api.account_result(db,aid)['account'];self.assertIsNone(account['birth_year'])
            year=api.academic()[0]-9
            staff_api.save_account(db,user,aid,{'birthYear':year,'revision':account['revision']})
            self.assertEqual(staff_api.account_result(db,aid)['account']['birth_year'],year)
            self.assertEqual(db.execute('SELECT actual_birth_year FROM family_children WHERE student_id=?',(sid,)).fetchone()[0],year)


if __name__=='__main__':unittest.main()
