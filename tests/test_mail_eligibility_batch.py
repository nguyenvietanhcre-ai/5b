import unittest
import test_mail_delivery as fixtures
from backend import platform_api as api,mail_reports as reports


class MailEligibilityBatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.MailTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.ids=self.f.children()
    def test_count_batch_is_constant_and_consent_and_status_are_live(self):
        with api.connect(self.f.path,True)as db:
            counts=[]
            for recipients in({self.f.fid:self.f.email},{self.f.fid:self.f.email,**{i:'missing@example.invalid'for i in range(10000,10100)}}):
                db.invalidate()
                sql=[];db.set_trace_callback(sql.append);value=reports.eligible_many(db,recipients,counts=True);db.set_trace_callback(None)
                self.assertEqual(value[self.f.fid],2);self.assertFalse(any('full_name'in s for s in sql))
                counts.append(sum(s.lstrip().upper().startswith(('SELECT','WITH'))and'sqlite_master'not in s for s in sql))
            self.assertEqual(counts[0],counts[1])
            self.assertEqual(reports.eligible(db,self.f.fid,self.f.email.upper()),[])
            db.execute("UPDATE accounts SET status='suspended'WHERE id=(SELECT account_id FROM students WHERE id=?)",(self.ids[0],))
            self.assertEqual(reports.eligible_many(db,{self.f.fid:self.f.email},counts=True)[self.f.fid],1)
            db.execute('UPDATE mail_recipients SET opted_in=0 WHERE family_id=?',(self.f.fid,))
            self.assertEqual(reports.eligible(db,self.f.fid,self.f.email),[])
