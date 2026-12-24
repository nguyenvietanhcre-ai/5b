"""Opt-in SQL-only writers. Unknown routes retain the preflight protocol."""
import re
WRITERS=re.compile(r'(?:/api/v1/exams/[0-9]+/(?:answers|submit|scratch(?:/beacon)?|pause|resume)'
 r'|/api/v1/school-exams/attempts/[a-f0-9]{32}/(?:answers|save|submit|scratch(?:/beacon)?)'
 r'|/api/v1/practice-ai/jobs/[a-f0-9]{32}/(?:confirm|retry|repair))')
def known_writer(method,path):
    return method=='POST'and(path in('/api/v1/arena','/api/staff/email/prepare')or bool(WRITERS.fullmatch(path)))
