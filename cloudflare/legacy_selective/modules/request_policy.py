"""Declared SQL writers on reviewed existing legacy routes only."""
import re
WRITERS=re.compile(r'(?:/api/v1/exams/[0-9]+/(?:answers|submit|scratch)'
 r'|/api/v1/school-exams/attempts/[a-f0-9]{32}/(?:answers|save|submit|scratch))')
def known_writer(method,path):
    return method=='POST'and(path=='/api/v1/arena'or bool(WRITERS.fullmatch(path)))
