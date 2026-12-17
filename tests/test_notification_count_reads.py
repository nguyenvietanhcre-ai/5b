import json,sqlite3,unittest
from datetime import timedelta
from unittest.mock import patch
from backend import platform_api as api,learning_insights


class NotificationCountReadsTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
        self.db.executescript('''CREATE TABLE learning_events(id TEXT PRIMARY KEY,revision INTEGER,title TEXT,grade INTEGER,status TEXT,kind TEXT,opens_at TEXT,closes_at TEXT,created_at TEXT,results_at TEXT,snapshot_json TEXT);
CREATE TABLE learning_event_roster(event_id TEXT,student_id INTEGER);
CREATE TABLE learning_event_attempts(id TEXT PRIMARY KEY,event_id TEXT,student_id INTEGER,first_attempt INTEGER,revision INTEGER,earned REAL,maximum REAL,published_at TEXT,submitted_at TEXT);
CREATE TABLE learning_notice_reads(student_id INTEGER,notice_key TEXT,created_at TEXT);''')
        self.session={'student_id':1,'birth_year':2016}

    def test_badge_counts_match_notice_window_roster_release_and_read_marks_without_payload(self):
        now=api.now();before=api.stamp(now-timedelta(days=1));after=api.stamp(now+timedelta(days=1))
        for i in range(240):
            eid='e'+str(i)
            self.db.execute('INSERT INTO learning_events VALUES(?,1,?,5,\'published\',?,?,?,?,?,?)',(eid,'Đề '+str(i),'graded'if i%3==0 else'practice',before,after,api.stamp(now-timedelta(minutes=i)),after if i%7==0 else before,json.dumps({'unused':'x'*1000})))
            if i%2==0:self.db.execute('INSERT INTO learning_event_roster VALUES(?,1)',(eid,))
            if i%5==0:self.db.execute('INSERT INTO learning_event_attempts VALUES(?,?,1,1,2,5,10,?,?)',('a'+str(i),eid,before,before))
            if i%11==0:self.db.execute('INSERT INTO learning_notice_reads VALUES(1,?,?)',('event:'+eid+':1',before))
        self.db.commit();self.db.execute('PRAGMA query_only=ON');sql=[];self.db.set_trace_callback(sql.append)
        with patch.object(api,'grade_for_student',return_value=5):
            full=learning_insights.notifications(self.db,self.session,finalize_due=False)
            sql.clear();count=learning_insights.notification_counts(self.db,self.session)
        self.assertEqual(count,{k:full[k]for k in('unreadCount','newEvents','newResults')})
        self.assertEqual(len(sql),1);self.assertNotIn('rows',count)
        self.assertFalse(any('snapshot_json'in q or'SELECT *'in q or q.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','BEGIN IMMEDIATE'))for q in sql))
