"""Project source-first review weights without changing stored attempts or AI results."""
import re
from decimal import Decimal,ROUND_HALF_UP
from functools import lru_cache

VERSION='school-matrix-20261221-v2'
TEN=Decimal(10)

def _positions(value):
    result=[]
    for part in str(value).split(','):
        match=re.fullmatch(r'\s*(\d+)(?:\s*-\s*(\d+))?\s*',part)
        if not match:return []
        lo=int(match[1]);hi=int(match[2]or lo)
        if not 1<=lo<=hi<=200:return []
        result.extend(range(lo,hi+1))
    return result

@lru_cache(maxsize=1)
def _profiles():
    from .school_catalogue import D,learning_manifest
    return learning_manifest()['questions']if(D/'learning-policy.json').exists()else{}

def rubric(paper):
    saved=paper.get('rubric')
    if isinstance(saved,dict)and isinstance(saved.get('scoring_rules'),list):return saved,'saved-matrix'
    from . import cdnc_school
    code={'amsterdam':'AMS','ha-noi-amsterdam':'AMS'}.get(paper.get('school'))
    if code is None:
        try:code=cdnc_school.resolve_school(paper.get('school'))
        except (ValueError,TypeError,cdnc_school.api.APIError):return None,'missing-matrix'
    _,rules,_=cdnc_school.configuration()
    return next((r for r in rules['rubrics']if r['school_code']==code),None),'school-matrix'

def groups(paper):
    from .practice_assessment import manifest
    metadata=manifest();result={}
    ordered=sorted(enumerate(paper['questions']),key=lambda x:x[1].get('originalPosition',x[0]+1))
    for index,q in ordered:
        group=(q.get('source')or{}).get('excerptGroup');meta=metadata.get(q.get('id'),{})
        if group is None:group=meta.get('parentLabel')or _profiles().get(q.get('id'),{}).get('group')or 'position:'+str(index)
        result.setdefault(str(group),[]).append(index)
    return list(result.values())

def _split(total,ratios):
    """Finite decimals; the final remainder preserves the exact section sum."""
    denominator=sum(ratios);values=[]
    for ratio in ratios[:-1]:values.append((total*ratio/denominator).quantize(Decimal('.000001'),rounding=ROUND_HALF_UP))
    return [*values,total-sum(values)]

def _objective_weights(total,indices,infos):
    # Prefer a common simple value, including three questions per point.
    # Otherwise apportion quarter-points, giving harder items the remainder.
    n=len(indices);unit=total/n
    if unit in (Decimal('.25'),Decimal('.5'),Decimal('.75'),Decimal(1))or total*3==n:
        return _split(total,[Decimal(1)]*n)
    quarter=Decimal('.25');units=total/quarter
    if units==units.to_integral_value()and units>=n:
        lo=int(units)//n;extra=int(units)%n;out={i:lo*quarter for i in indices}
        ranked=sorted(indices,key=lambda i:(-infos[i]['difficulty'],i))
        for i in ranked[:extra]:out[i]+=quarter
        return [out[i]for i in indices]
    return _split(total,[Decimal(1)]*n)

def _info(questions,indices):
    from .practice_assessment import manifest
    qs=[questions[i]for i in indices];profiles=[_profiles().get(q.get('id'),{})for q in qs]
    fields=[f for q,p in zip(qs,profiles)for f in q.get('answerFields',p.get('fields',[]))if f['kind']!='explanation']
    # Some source short answers need AI without becoming an essay section.
    essay=any(q.get('questionType')=='ESSAY'or q.get('assessment',{}).get('classification')=='essay'or
        'tự luận'in str(q.get('source',{}).get('section','')).lower()for q in qs)
    kind='ESSAY'if essay else'MCQ'if any(q.get('options')for q in qs)else'FILL'
    difficulty=max((q.get('difficulty',p.get('difficulty',1))or 1)for q,p in zip(qs,profiles))
    parent=[manifest().get(q.get('id'),{}).get('parentMaxPoints')for q in qs]
    return {'type':kind,'parts':max(len(indices),len(fields)),'difficulty':difficulty,'parent':next((x for x in parent if x is not None),None)}

def apply(paper):
    from .practice_assessment import points
    questions=paper['questions'];known=[points(q.get('assessment',{}).get('maxPoints'))for q in questions]
    def finish(state,basis,school=None,reason=None):
        complete=bool(questions)and all(v is not None for v in known)
        paper['scorePolicy']={'version':VERSION,'state':'ready'if complete else state,'basis':basis,
            'school':school,'maximum':str(sum(known))if complete else None,'reason':reason,
            'required':paper.get('kind')=='official'or bool(paper.get('rubric')or paper.get('cdncBank'))}
        return paper
    if questions and all(v is not None for v in known):return finish('ready','saved-points')
    ruleset,basis=rubric(paper)
    if not ruleset:return finish('missing','missing-matrix')
    school=ruleset.get('school_code');rules={}
    for rule in ruleset['scoring_rules']:
        for position in _positions(rule.get('questions')):
            if position in rules:return finish('unmatched',basis,school,'matrix-positions')
            rules[position]=rule
    grouped=groups(paper);infos=[_info(questions,g)for g in grouped]
    exact=set(rules)==set(range(1,len(grouped)+1))
    official=paper.get('kind')=='official'
    if not official and not exact:return finish('unmatched',basis,school,'matrix-positions')
    allocations={}
    if official:
        matrix_total=points(ruleset.get('max_score'))
        if matrix_total is None:return finish('unmatched',basis,school,'matrix-total')
        if exact:
            for pos,info in enumerate(infos,1):
                if info['type']!='ESSAY'and rules[pos]['type']=='ESSAY':info['type']='ESSAY'
        essays=[i for i,v in enumerate(infos)if v['type']=='ESSAY'];objective=[i for i,v in enumerate(infos)if v['type']!='ESSAY']
        essay_budget=sum(points(r['points_per_question'])or Decimal(0)for r in rules.values()if r['type']=='ESSAY')/matrix_total*TEN
        fixed={}
        for i,(indices,info)in enumerate(zip(grouped,infos)):
            if all(known[j]is not None for j in indices):fixed[i]=sum(known[j]for j in indices)
            elif points(info['parent'])is not None:fixed[i]=points(info['parent'])
        free=[i for i in essays if i not in fixed]
        base={i:Decimal(1)for i in free}
        fixed_essay=sum(fixed.get(i,Decimal(0))for i in essays)
        fixed_objective=sum(fixed.get(i,Decimal(0))for i in objective)
        # Keep the matrix part ratio whenever it fits the real paper. With a
        # different historical question count, reserve simple objective points
        # first and choose the nearest feasible whole-point essay allocation.
        candidates=[]
        for extra in range(len(free)+1):
            essay_total=fixed_essay+len(free)+extra;rest=TEN-essay_total-fixed_objective
            count=sum(i not in fixed for i in objective)
            if(count and rest>0)or(not count and rest==0):
                simple=count>0 and(rest/count in(Decimal('.25'),Decimal('.5'),Decimal('.75'),Decimal(1))or rest*3==count)
                candidates.append((abs(essay_total-essay_budget),not simple,extra))
        if not candidates:return finish('unmatched',basis,school,'essay-budget-conflict')
        remaining=min(candidates)[2]
        promote=sorted(free,key=lambda i:(-infos[i]['difficulty'],-(points(rules.get(i+1,{}).get('points_per_question'))or Decimal(0)),i))
        for i in promote[:int(remaining)]:base[i]=Decimal(2)
        allocations.update(fixed);allocations.update(base)
        objective_budget=TEN-sum(allocations.get(i,Decimal(0))for i in essays)
        free_objective=[i for i in objective if i not in fixed]
        rest=objective_budget-sum(fixed.get(i,Decimal(0))for i in objective)
        if free_objective:
            if rest<=0:return finish('unmatched',basis,school,'objective-budget-conflict')
            kinds={infos[i]['type']for i in free_objective}
            budgets={k:sum(points(r['points_per_question'])or Decimal(0)for r in rules.values()if r['type']==k)for k in kinds}
            if len(kinds)>1 and all(budgets.values())and not fixed:
                part_totals=_split(rest,[budgets[k]for k in sorted(kinds)])
                for k,total in zip(sorted(kinds),part_totals):
                    ids=[i for i in free_objective if infos[i]['type']==k]
                    allocations.update(zip(ids,_objective_weights(total,ids,infos)))
            else:allocations.update(zip(free_objective,_objective_weights(rest,free_objective,infos)))
        elif rest!=0:return finish('unmatched',basis,school,'objective-budget-conflict')
        basis='source-and-school-matrix'
    else:allocations={i:points(rules[i+1].get('points_per_question'))for i in range(len(grouped))}
    for i,indices in enumerate(grouped):
        total=allocations.get(i)
        if total is None:continue
        if len(indices)==1:weights=[total]
        else:
            sub=[points(x)for x in rules.get(i+1,{}).get('sub_question_weights',[])]if exact else[]
            if len(sub)==len(indices)and all(sub):weights=_split(total,sub)
            else:weights=_split(total,[Decimal(1)]*len(indices))
        if any(known[j]is not None and known[j]!=weight for j,weight in zip(indices,weights)):continue
        for part,(index,weight)in enumerate(zip(indices,weights),1):
            if known[index]is not None:continue
            questions[index]['assessment']={**questions[index].get('assessment',{}),'maxPoints':str(weight),'pointStatus':'matrix',
                'scoringBasis':{'version':VERSION,'school':school,'basis':basis,'position':i+1,'part':part}}
            known[index]=weight
    return finish('unmatched',basis,school)

def total(questions):
    from .practice_assessment import points
    maximum=Decimal(0);earned=Decimal(0)
    for q in questions:
        m=points(q.get('assessment',{}).get('maxPoints'))
        if m is None or q.get('correct')is None:return None
        partial=q.get('earnedPoints')
        try:e=Decimal(str(partial))if partial is not None else m if q['correct']else Decimal(0)
        except Exception:return None
        if not e.is_finite()or not 0<=e<=m:return None
        maximum+=m;earned+=e
    return float(earned/maximum*TEN)if maximum else None
