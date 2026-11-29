"""Restore seven misparsed A: givens from retained, original workbook rows.

The original published versions remain immutable for historical attempts.
"""
import hashlib,json,re
from pathlib import Path
from . import platform_api as api
from .sgk_editorial import current

def parse_original(original):
 text=original['originalPrompt'];marks=list(re.finditer(r'(?m)^\s*([A-D])[.)]\s+',text))
 if not 2<=len(marks)<=4 or [m[1] for m in marks]!=list('ABCD')[:len(marks)]:raise ValueError('Invalid source choices')
 stem=text[:marks[0].start()].strip();options=[text[m.end():(marks[i+1].start() if i+1<len(marks) else len(text))].strip() for i,m in enumerate(marks)]
 answer=re.match(r'^([A-D])[.)]\s*',original['sourceAnswer'])
 if not stem or not answer or len(set(options))!=len(options) or not all(options):raise ValueError('Invalid original MCQ')
 index=ord(answer[1])-65
 if original['sourceAnswer'][answer.end():].strip()!=options[index]:raise ValueError('Source answer mismatch')
 return stem,options,index

def import_patch(database,path,expected):
 from .database import initialize
 from .sgk_free_bank import packed,math_blocks,content_pin
 from .question_access import version
 from .lesson_library import validate_svg
 from .sgk_reading import format_stem,lines
 raw=Path(path).read_bytes();sha=hashlib.sha256(raw).hexdigest()
 if sha!=expected:raise ValueError('Correction SHA mismatch')
 pack=json.loads(raw);initialize(Path(database))
 with api.connect(Path(database),True) as db:
  previous=db.execute('SELECT sha256 FROM sgk_editorial_patches WHERE revision=?',(pack['revision'],)).fetchone()
  if previous:
   if previous[0]!=sha:raise ValueError('Immutable correction conflict')
   return {'alreadyImported':True}
  edition=current(db)
  if not edition or edition['sha256']!=pack['baseSha256'] or len(pack['questions'])!=7:raise ValueError('Invalid correction base')
  for key,a in pack['assets'].items():
   payload=a['text'].encode();validate_svg(payload)
   if hashlib.sha256(payload).hexdigest()!=key:raise ValueError('Invalid figure')
   db.execute('INSERT OR IGNORE INTO sgk_free_assets VALUES(?,?,?,?,?,?,?)',(key,'image/svg+xml',payload,a['alt'],a['width'],a['height'],packed(a['scene'])))
  for q in pack['questions']:
   old=db.execute('SELECT * FROM sgk_editorial_versions WHERE content_key=? ORDER BY revision DESC LIMIT 1',(q['id'],)).fetchone()
   if not old or old['revision']!=2:raise ValueError('Unexpected correction version')
   meta=json.loads(old['metadata_json']);source=json.loads(db.execute('SELECT source_json FROM sgk_free_source_rows WHERE source_key=?',(q['id'],)).fetchone()[0])
   stem,options,index=parse_original(source['original'])
   if meta['stem'].strip() or q['stem']!=format_stem(re.sub(r';\s*(?=[ABC]:)','\n',stem)) or q['options']!=options or q['answerIndex']!=index or q['answer']!=options[index]:raise ValueError('Correction must match retained source exactly')
   for key in ('grade','topicKey','sourceLevel','difficulty','summary','sourceSha','sourceRow','sourceType','status','curriculum'):
    if q[key]!=meta[key]:raise ValueError('Unapproved semantic change: '+key)
   if q['revision']!=3 or q['promptLines']!=lines(q['stem']):raise ValueError('Invalid corrected presentation')
   v=version(db,old['version_id']);rule=json.loads(v['grading_rule_json']);rule.update(answer=q['answer'])
   identity=db.execute('INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json) VALUES(?,3,?,?,?,?,?,?,?,?)',(v['question_id'],v['difficulty'],v['curriculum_week'],packed(math_blocks(q['stem'])),packed(rule),v['solution_steps_json'],v['hints_json'],v['status'],packed(q['options']))).lastrowid
   metadata=packed(q);db.execute('INSERT INTO sgk_editorial_versions VALUES(?,3,?,?,?,?,?,?,?,?,?,?,?)',(q['id'],identity,old['version_id'],old['edition'],q['grade'],q['topicKey'],q['sourceLevel'],q['status'],content_pin(version(db,identity),metadata,q['imageSha']),metadata,q['imageSha'],old['available_week']))
  db.execute('INSERT INTO sgk_editorial_patches VALUES(?,?,?,?)',(pack['revision'],sha,pack['baseSha256'],api.stamp()))
  if db.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('Foreign key failure')
 return {'corrected':7,'newAssets':len(pack['assets']),'sha256':sha}

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('package');p.add_argument('--database',required=True);p.add_argument('--expected-sha256',required=True);a=p.parse_args();print(json.dumps(import_patch(a.database,a.package,a.expected_sha256)))
