"""Build a fresh local store from an explicit reference snapshot, never restore test history."""
import argparse,hashlib,json,sqlite3
from pathlib import Path
from backend.database import initialize
from backend import platform_api as api
from backend.school_catalogue import initialize as initialize_school
from backend.ai_feedback import SCHEMA as AI_SCHEMA

def build(source,target):
 source=Path(source).resolve();target=Path(target).resolve()
 if source==target or target.exists():raise ValueError('Fresh distinct target required; no existing database is overwritten')
 target.parent.mkdir(parents=True,exist_ok=True)
 initialize(target);api.initialize_catalog(target)
 # Input is a completed SQLite backup, mounted read-only without WAL sidecars.
 src=sqlite3.connect(source.as_uri()+'?mode=ro&immutable=1',uri=True);src.row_factory=sqlite3.Row;src.execute('BEGIN')
 lessons=src.execute("SELECT * FROM lessons WHERE publication_status='published' AND json_extract(presentation_json,'$.contentStatus')='outline'").fetchall()
 if len(lessons)!=408:raise ValueError('Expected the approved 408 lecture outlines')
 topic_ids={r['topic_id'] for r in lessons}
 topics=[r for r in src.execute('SELECT * FROM topics') if r['id'] in topic_ids or str(r['client_key'] or '').startswith('sgk.g')]
 admin=src.execute("SELECT * FROM staff_users WHERE role='admin' AND status='active' ORDER BY id LIMIT 1").fetchone()
 if not admin:raise ValueError('One existing active administrator is required')
 def insert(db,table,row,replace=False):
  row=dict(row);keys=list(row);db.execute(('INSERT OR REPLACE' if replace else 'INSERT')+' INTO '+table+'('+','.join(keys)+') VALUES('+','.join('?' for _ in keys)+')',[row[k] for k in keys])
 with api.connect(target,True) as db:
  insert(db,'staff_users',admin)
  for r in topics:insert(db,'topics',r)
  for r in lessons:insert(db,'lessons',r)
  # Keep configuration, not private-bank seed markers or historical user state.
  for r in src.execute('SELECT * FROM system_settings'):
   if r['name']=='private_question_bank':continue
   row=dict(r);row['staff_id']=admin['id'] if row.get('staff_id') is not None else None;insert(db,'system_settings',row,True)
  for r in src.execute('SELECT * FROM website_business'):insert(db,'website_business',r,True)
  db.execute("UPDATE question_access_policy SET mode='classified',baseline='clean-localhost-awaiting-new-bank-v1' WHERE id=1")
  initialize_school(db)
  report={'profile':'clean-localhost-v1','topics':len(topics),'outlines':len(lessons),'administrators':1,
          'questions':db.execute('SELECT count(*) FROM questions').fetchone()[0],
          'questionVersions':db.execute('SELECT count(*) FROM question_versions').fetchone()[0],
          'studentAccounts':db.execute('SELECT count(*) FROM accounts').fetchone()[0],
          'officialPapers':db.execute("SELECT count(*) FROM school_paper_versions WHERE kind='official'").fetchone()[0],
          'simulationPapers':db.execute("SELECT count(*) FROM school_paper_versions WHERE kind='simulation'").fetchone()[0],
          'officialSlots':db.execute('SELECT count(*) FROM school_question_versions').fetchone()[0],
          'integrity':db.execute('PRAGMA integrity_check').fetchone()[0],
          'foreignKeys':len(db.execute('PRAGMA foreign_key_check').fetchall())}
  assert report['questions']==report['questionVersions']==report['studentAccounts']==report['simulationPapers']==0
  assert report['officialPapers']==64 and report['officialSlots']==960 and report['integrity']=='ok' and report['foreignKeys']==0
  db.execute('INSERT OR REPLACE INTO system_settings(name,value_json,updated_at) VALUES(?,?,?)',('clean_library',api.packed(report),api.stamp()))
 src.close()
 ai=target.parent/'ai-feedback-pilot.sqlite3'
 if ai.exists():raise ValueError('Fresh AI target required')
 with sqlite3.connect(ai) as db:db.executescript(AI_SCHEMA)
 return report

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--source',required=True);parser.add_argument('--target',required=True)
 args=parser.parse_args();print(json.dumps(build(args.source,args.target)))
if __name__=='__main__':main()
