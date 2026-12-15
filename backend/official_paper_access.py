"""Current solution permissions, applied to copies of immutable paper snapshots."""
from .solution_presentation import clean_text

def summary_only(db,student_id,paper):
    if db is None or paper.get('kind')!='official':return False
    row=db.execute('SELECT account_id FROM students WHERE id=?',(student_id,)).fetchone()
    from .learning_update import membership
    return not row or membership(db,{'account_id':row[0],'student_id':student_id})=='Free'

def summary(question):
    # Reuse the authored approach and final answer; do not fabricate a new proof
    # or expose the detailed steps, option rationales, lesson or solution images.
    return clean_text(question.get('method')or '')

def restrict(item):
    text=summary(item)
    for key in ('nativeLesson','nativeSummary','nativeSolutionDiagrams','solution','thinking','keyPoint','choiceRationales'):
        item.pop(key,None)
    item.update(solutionMode='summary',summary=text,method='',steps=[text]if text else[],rationales=[])
    return item
