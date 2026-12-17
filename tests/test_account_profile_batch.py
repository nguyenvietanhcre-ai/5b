import unittest
import test_family_child_limit as fixtures
from backend import platform_api as api,staff_api as staff


class AccountProfileBatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.FamilyChildLimitTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.add(1);self.f.unlock();self.f.add(2);self.f.add(3)
    def test_profile_matches_live_policy_with_constant_reads_for_one_and_three(self):
        with api.connect(self.f.path,True)as db:
            rows=list(db.execute('SELECT a.id,a.login_identifier,a.birth_year,a.status,a.vip_expires_at,a.is_demo,a.revision,a.deleted_at,s.id student_id,s.full_name FROM accounts a JOIN students s ON s.account_id=a.id ORDER BY a.id'))
            db.execute("UPDATE accounts SET vip_plus_expires_at='2099-01-01T00:00:00Z'WHERE id=?",(rows[-1]['id'],))
            expected=[staff.account_profile(db,r)for r in rows];counts=[]
            for selected in(rows[:1],rows):
                sql=[];db.set_trace_callback(sql.append);actual=staff.account_profiles(db,selected);db.set_trace_callback(None)
                self.assertEqual(actual,expected[:len(selected)]);counts.append(len(sql))
                self.assertFalse(any('password_hash'in s for s in sql))
            self.assertEqual(counts[0],counts[1],counts)
            self.assertEqual(api.grades_for_students(db,((r['student_id'],r['birth_year'])for r in rows)),{r['student_id']:api.grade_for_student(db,r['student_id'],r['birth_year'])for r in rows})
