"""Server-owned assessment metadata; unknown source weights stay unknown."""
import json,re
from decimal import Decimal,InvalidOperation
from functools import lru_cache
from pathlib import Path

VERSION='practice-essay-20261210-v1'
@lru_cache(maxsize=1)
def manifest():
 p=Path(__file__).with_name('school-exam-data')/'assessment-v1.json'
 return json.loads(p.read_text(encoding='utf-8'))['questions'] if p.exists() else {}

def points(value):
 try:
  x=Decimal(str(value))
  return x if x.is_finite() and 0<x<=100 else None
 except (InvalidOperation,ValueError,TypeError):return None

def metadata(question):
 source=manifest().get(question.get('id'),{})
 maximum=points(question.get('maxPoints'))or points(source.get('maxPoints'))
 return {'version':VERSION,'maxPoints':str(maximum)if maximum is not None else None,
         'pointStatus':'verified'if maximum is not None else 'unverified',
         'classification':source.get('classification'),'sourceNote':source.get('reason','')}

def main_rule(rule,mode):
 # Free short numeric answers never become essays because they use text input.
 return 'essay' if rule.get('responseType')=='essay' or rule.get('requiresExplanation') is True or rule.get('essay') is True else mode

def rubric(question):
 text=question.get('problem',question.get('text',''))
 detail=[str(x) for x in question.get('steps',[]) if str(x).strip()]
 if not detail:detail=[str(question.get('answer',''))]
 if not text or not any(detail) or question.get('status','solved')!='solved' or question.get('source',{}).get('missingSource') or question.get('source',{}).get('missingEssentialFigure'):
  return None
 titles=['Hiểu dữ kiện và yêu cầu của đề','Chọn cách giải phù hợp','Thực hiện các phép tính','Lập luận và trình bày các bước','Kết luận đầy đủ, đúng đơn vị']
 images=[d['dataUrl']for d in question.get('nativeDiagrams',[])if isinstance(d,dict)and isinstance(d.get('dataUrl'),str)and d['dataUrl'].startswith(('data:image/png;base64,','data:image/jpeg;base64,','data:image/webp;base64,'))]
 if question.get('nativeDiagrams') and len(images)!=len(question['nativeDiagrams']):return None
 native=question.get('gradingRule',{}).get('nativeGroups')or question.get('nativeGroups')
 if native:
  from .cdnc_answers import answer_text,numeric
  weights=[numeric(g.get('group_weight_ratio',1)) for g in native]
  if any(w is None or w<=0 for w in weights):return None
  total=sum(weights)
  criteria=[{'title':g.get('label')or 'Trình bày ý '+str(i+1),'points':float(w/total*10),'reference':detail,'expected':answer_text({'nativeGroups':[g]})}for i,(g,w)in enumerate(zip(native,weights))]
  return {'key':question.get('contentKey',question.get('id','practice')),'revision':question.get('revision',1),'prompt':text,'contextImages':images[:4],
          'thinking':str(question.get('method','Xác định quan hệ giữa các dữ kiện.')),'insight':'Đánh giá lập luận và chấp nhận mọi cách giải đúng phù hợp tiểu học; trọng số theo từng ý của câu nguồn.',
          'detail':detail,'rubric':criteria,'review':'assistant-adapted-source; teacher-review-pending','assessmentVersion':VERSION}
 return {'key':question.get('id','practice'),'revision':question.get('revision',1),'prompt':text,'contextImages':images[:4],
         'thinking':str(question.get('method','Xác định quan hệ giữa các dữ kiện.')),
         'insight':'Chấp nhận mọi cách giải đúng phù hợp với kiến thức tiểu học.',
         'detail':detail,'rubric':[{'title':t,'points':2,'reference':detail,'expected':str(question.get('answer',''))}for t in titles],
         'review':'assistant-prepared; teacher-review-pending','assessmentVersion':VERSION}

def earned(maximum,score):
 maximum=points(maximum)
 try:s=Decimal(str(score))
 except (InvalidOperation,ValueError):return None
 if maximum is None or not s.is_finite() or not 0<=s<=10:return None
 return str(maximum*s/Decimal(10))

def school_question(question):
 import copy
 q=copy.deepcopy(question);meta=metadata(q);q['assessment']=meta
 if meta['classification']=='essay' or q.get('requiresExplanation'):
  q.update(responseMode='essay',requiresExplanation=True)
  q['grading']={**q.get('grading',{}),'mode':'manual'}
  if q.get('answerFields')is not None and not any(f['kind']=='explanation'for f in q['answerFields']):
   q['answerFields'].append({'id':'explanation','label':'Trình bày cách giải','kind':'explanation','unit':'','auto':False,'expected':''})
  q['answerInstruction']='Em trình bày các bước giải bằng chữ hoặc tải ảnh bài làm; AI chỉ chấm phần tự luận sau khi nộp.'
 return q

def school_paper(paper):
 from .matrix_scoring import apply
 return apply({**paper,'questions':[school_question(q)for q in paper['questions']]})


def free_school_paper(paper):
 """Restore the original free presentation without changing stored snapshots."""
 import copy
 from .school_catalogue import learning_manifest
 p=copy.deepcopy(paper);profiles=learning_manifest()['questions']
 for q in p['questions']:
  if q.pop('assessment',None) is None:continue
  profile=profiles.get(q.get('id'))
  if not profile or q.get('answerFields') is None:continue
  q.update(requiresExplanation=profile['requiresExplanation'],answerFields=copy.deepcopy(profile['fields']),answerInstruction=profile['instruction'],unorderedAnswers=profile['unorderedAnswers'])
  q['responseMode']='essay' if q['requiresExplanation'] else 'typed'
  q['grading']={'mode':'manual' if q['requiresExplanation'] or any(not f['auto']for f in q['answerFields']) else 'fields'}
 return p


def has_final_answer(rule):
 if rule.get('nativeGroups'):
  from .cdnc_answers import fields,expected_key
  inputs=fields(rule['nativeGroups'])
  return bool(inputs) and all(expected_key(f)is not None for f in inputs)
 expected=rule.get('answer')
 return rule.get('hasFinalAnswer',expected is not None and bool(str(expected).strip())) is not False

def answer_correct(rule,value):
 from .answers import matches
 return has_final_answer(rule) and matches(value,rule)

def school_answer_state(question,answer):
 if question.get('nativeGroups'):
  from .cdnc_answers import evaluate
  explanation=''
  try:
   value=json.loads(answer)
   if isinstance(value,dict):
    explanation=value.pop('explanation','')
    answer=json.dumps(value,ensure_ascii=False)
  except(ValueError,TypeError):pass
  check=evaluate(answer,{'nativeGroups':question['nativeGroups']})
  return check['correct'],explanation if isinstance(explanation,str)else ''
 from .school_catalogue import response_values,response_result
 fields=question.get('answerFields')
 if fields is None:return False,str(answer).strip()
 values=response_values(question,answer);short=[f for f in fields if f['kind']!='explanation']
 _,checks=response_result(question,answer);byid={x['id']:x['correct']for x in checks}
 correct=bool(short)and all(byid.get(f['id'])is True for f in short)
 text='\n'.join(values[f['id']]for f in fields if f['kind']=='explanation').strip()
 return correct,text
