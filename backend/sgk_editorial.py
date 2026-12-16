"""Append-only, explicitly authorized editorial versions of the source SGK bank."""
from .schema_capabilities import schema_probe
import hashlib,json
from pathlib import Path
from . import platform_api as api

def current(db):
 if not schema_probe(db,'sgk_editorial_batches').fetchone():return None
 return db.execute('SELECT * FROM sgk_editorial_batches WHERE active=1').fetchone()

def import_pack(database,path,expected):
 from .database import initialize
 from .sgk_free_bank import packed,math_blocks,content_pin
 from .question_access import version
 from .lesson_library import validate_svg
 raw=Path(path).read_bytes();sha=hashlib.sha256(raw).hexdigest()
 if sha!=expected:raise ValueError('Editorial SHA mismatch')
 pack=json.loads(raw)
 if len(pack['questions'])!=5295:raise ValueError('Incomplete edition')
 initialize(Path(database))
 with api.connect(Path(database),True) as db:
  existing=db.execute('SELECT sha256 FROM sgk_editorial_batches WHERE revision=?',(pack['revision'],)).fetchone()
  if existing:
   if existing[0]!=sha:raise ValueError('Immutable edition conflict')
   return {'alreadyImported':True}
  if current(db):raise ValueError('An active editorial edition already exists')
  base=db.execute('SELECT sha256 FROM sgk_free_batches WHERE active=1').fetchone()
  if not base or base[0]!=pack['sourceSha256']:raise ValueError('Source package mismatch')
  db.execute('INSERT INTO sgk_editorial_batches VALUES(?,?,?,?,1,?)',(pack['revision'],sha,pack['sourceSha256'],packed(pack['plan']),api.stamp()))
  for key,a in pack['assets'].items():
   value=a['text'].encode();validate_svg(value)
   if hashlib.sha256(value).hexdigest()!=key:raise ValueError('Figure checksum mismatch')
   db.execute('INSERT OR IGNORE INTO sgk_free_assets VALUES(?,?,?,?,?,?,?)',(key,'image/svg+xml',value,a['alt'],a['width'],a['height'],packed(a['scene'])))
  seen=set()
  for q in pack['questions']:
   if q['id'] in seen:raise ValueError('Duplicate question')
   seen.add(q['id']);old=db.execute('SELECT * FROM sgk_free_questions WHERE content_key=?',(q['id'],)).fetchone()
   if not old:raise ValueError('Missing source question')
   before=json.loads(old['metadata_json']);v=version(db,old['version_id']);w=q['curriculum']['availableWeek']
   for k in ('grade','options','answer','answerIndex','sourceSha','sourceRow','sourceType','access','responseMode','summary','status'):
    if q[k]!=before[k]:raise ValueError('Unapproved semantic change: '+q['id']+' '+k)
   if type(w) is not int or not 1<=w<=35 or q['revision']!=2:raise ValueError('Invalid curriculum')
   if len(q['optionDisplay'])!=len(q['options']) or q['stem']!='\n'.join(q['promptLines']):raise ValueError('Invalid presentation')
   revision=db.execute('SELECT max(revision)+1 FROM question_versions WHERE question_id=?',(v['question_id'],)).fetchone()[0]
   if revision!=2:raise ValueError('Unexpected prior revisions')
   identity=db.execute('INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json) VALUES(?,?,?,?,?,?,?,?,?,?)',(v['question_id'],revision,v['difficulty'],w,packed(math_blocks(q['stem'])),v['grading_rule_json'],v['solution_steps_json'],v['hints_json'],v['status'],v['options_json'])).lastrowid
   meta=packed(q);db.execute('INSERT INTO sgk_editorial_versions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(q['id'],revision,identity,v['id'],pack['revision'],q['grade'],q['topicKey'],q['sourceLevel'],q['status'],content_pin(version(db,identity),meta,q['imageSha']),meta,q['imageSha'],w))
  if db.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('Foreign key failure')
 return {'versions':len(seen),'newAssets':len(pack['assets']),'sha256':sha}

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('package');p.add_argument('--database',required=True);p.add_argument('--expected-sha256',required=True);a=p.parse_args();print(json.dumps(import_pack(a.database,a.package,a.expected_sha256)))
