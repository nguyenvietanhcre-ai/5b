"""School allocation with observed preferences, breadth and explicit level fallback."""
import collections,hashlib,heapq,json,secrets
from functools import lru_cache
from pathlib import Path
from . import cdnc_semantics as semantics

FALLBACK_COST=1_000_000

@lru_cache(maxsize=1)
def policy():return json.loads(Path(__file__).with_name('cdnc-school-topic-policy.json').read_text(encoding='utf-8'))

def policy_digest():
 return hashlib.sha256(Path(__file__).with_name('cdnc-school-topic-policy.json').read_bytes()+semantics.REVISION.encode()).hexdigest()

def _semantic(values,m):
 value=values.get(m['coreId'])
 return value if value is not None else semantics.native(m['topicKey'])

def pools(blueprint,infos,*,fallback=True):
 result={}
 for s in blueprint['slots']:
  levels=(s['level'],'+3'if s['level']=='+3+'else'+3+')if s['level']in('+3','+3+')and fallback else(s['level'],)
  result[s['pos']]=[v for v,m in infos.items()if m['questionType']==s['type']and m['practiceLevel']in levels and (s.get('thinking_tag')!='trick'or m['practiceLevel']!=s['level']or m.get('thinkingTag')=='trick')]
 return result

def _matching(pool,infos):
 owner={};assigned={}
 def assign(p,seen):
  for v in pool[p]:
   core=infos[v]['coreId']
   if core in seen:continue
   seen.add(core)
   if core not in owner or assign(owner[core],seen):owner[core]=p;assigned[p]=v;return True
  return False
 return assigned if all(assign(p,set())for p in sorted(pool,key=lambda p:len(pool[p])))else None

def feasible(blueprint,infos):
 p=pools(blueprint,infos,fallback=False);chosen=_matching(p,infos)
 if chosen is None:p=pools(blueprint,infos);chosen=_matching(p,infos)
 return chosen,p

def _cost(slot,m,semantic,profile,rng):
 observed=profile.get('conditionalMajorCounts',{})
 level='+3'if slot['level']=='+3+'else slot['level']
 counts=observed.get(slot['type']+'|'+level,{})
 if not counts:
  counts=collections.Counter()
  for key,value in observed.items():
   if key.endswith('|'+level):counts.update(value)
 maximum=max(counts.values(),default=0)
 # Unseen majors have finite, positive eligibility rather than a whitelist.
 weight=round(40*(1-counts.get(semantic['major'],0)/(maximum+1)))if maximum else 15
 preferred=0 if m['topicKey']in slot['sub_topics']else 15
 used=profile.get('_history',{}).get(m['questionType']+'|'+m['practiceLevel']+'|'+m['topicKey'],0)
 return (FALLBACK_COST if m['practiceLevel']!=slot['level']else 0)+weight+preferred+min(72,used*12)+rng.randrange(9)

def _solve(blueprint,infos,semantic,profile,pool,*,rng):
 """Min-cost flow: slot -> core -> subtopic -> major, capacity1 per original."""
 graph=[]
 def node():graph.append([]);return len(graph)-1
 def edge(a,b,cap,cost):
  graph[a].append([b,len(graph[b]),cap,cost]);graph[b].append([a,len(graph[a])-1,0,-cost])
 source=node();sink=node();slots={s['pos']:s for s in blueprint['slots']};slot_nodes={};core_nodes={};topic_nodes={};major_nodes={};chosen_edges={}
 for p in pool:slot_nodes[p]=node();edge(source,slot_nodes[p],1,0)
 core_meta={}
 for vids in pool.values():
  for vid in vids:
   m=infos[vid];core_meta.setdefault(m['coreId'],m)
 for core,m in core_meta.items():
  core_nodes[core]=node();topic=m['topicKey'];major=_semantic(semantic,m)['major']
  if topic not in topic_nodes:topic_nodes[topic]=node()
  if major not in major_nodes:major_nodes[major]=node()
  edge(core_nodes[core],topic_nodes[topic],1,0)
 n=len(pool)
 for topic,tn in topic_nodes.items():
  major=topic[:4]
  for i in range(n):edge(tn,major_nodes[major],1,i*18)
 for mn in major_nodes.values():
  for i in range(n):edge(mn,sink,1,i*5)
 for p,vids in pool.items():
  # A core may have multiple ready variants of the requested response type.
  best={}
  for vid in vids:
   m=infos[vid];core=m['coreId'];cost=_cost(slots[p],m,_semantic(semantic,m),profile,rng)
   if core not in best or cost<best[core][0]:best[core]=(cost,vid)
  for core,(cost,vid)in best.items():
   index=len(graph[slot_nodes[p]]);edge(slot_nodes[p],core_nodes[core],1,cost);chosen_edges[(p,vid)]=(slot_nodes[p],index)
 potential=[0]*len(graph);flow=0;total=0
 while flow<n:
  distance=[10**30]*len(graph);distance[source]=0;previous={};heap=[(0,source)]
  while heap:
   dist,a=heapq.heappop(heap)
   if dist!=distance[a]:continue
   for i,e in enumerate(graph[a]):
    b,_,cap,cost=e
    nd=dist+cost+potential[a]-potential[b]
    if cap and nd<distance[b]:distance[b]=nd;previous[b]=(a,i);heapq.heappush(heap,(nd,b))
  if sink not in previous:return None
  for a,dist in enumerate(distance):
   if dist<10**30:potential[a]+=dist
  a=sink
  while a!=source:
   old,i=previous[a];e=graph[old][i];e[2]-=1;graph[a][e[1]][2]+=1;total+=e[3];a=old
  flow+=1
 return {p:vid for(p,vid),(a,i)in chosen_edges.items()if graph[a][i][2]==0}

def compact_candidates(blueprint,infos,semantic,rng):
 """Equivalent cores need at most N representatives for N slots.

 Group by all remaining variant capabilities, topic and semantic features.
 Each group has identical eligibility/presence costs; retaining N whole cores
 preserves any feasible exact/fallback assignment, including rare variants.
 """
 cores=collections.defaultdict(list)
 for vid,m in infos.items():cores[m['coreId']].append(vid)
 groups=collections.defaultdict(list)
 for core,vids in cores.items():
  signatures=tuple(sorted((infos[v]['topicKey'],infos[v]['questionType'],infos[v]['practiceLevel'],infos[v].get('thinkingTag')or'',tuple(sorted(_semantic(semantic,infos[v])['features'])))for v in vids))
  groups[signatures].append(core)
 keep=set();n=len(blueprint['slots'])
 for values in groups.values():
  rng.shuffle(values)
  keep.update(values[:n])
 return {v:m for v,m in infos.items()if m['coreId']in keep}

def allocate(blueprint,infos,semantic,*,rng=None,usage=None):
 rng=rng or secrets.SystemRandom();profile={**policy()['schools'].get(blueprint['school_code'],{}),'_history':usage or{}}
 infos=compact_candidates(blueprint,infos,semantic,rng)
 initial,pool=feasible(blueprint,infos)
 if initial is None:return None,{'ready':False}
 # Match each slot's exact requested level first. Only an infeasible exact
 # paper enables symmetric +3/+3+ substitution, minimizing its count globally.
 exact=pools(blueprint,infos,fallback=False)
 if _matching(exact,infos)is not None:pool=exact
 selected=_solve(blueprint,infos,semantic,profile,pool,rng=rng)
 slots={s['pos']:s for s in blueprint['slots']}
 fallbacks=lambda chosen:sum(infos[v]['practiceLevel']!=slots[p]['level']for p,v in chosen.items())
 minimum_fallbacks=fallbacks(selected);anchored={};waived=[]
 targets=[f for f,data in profile.get('featurePresence',{}).items()if data['independentYears']>=policy()['minimumIndependentYears']and data['observedRate']>=policy()['presenceThreshold']]
 # Triangle implies geometry, so preserve the narrower requirement first.
 targets.sort(key=lambda f:(f!='triangle',f))
 for feature in targets:
  current={f for v in selected.values()for f in _semantic(semantic,infos[v])['features']}
  if feature in current:
   # Pin a compatible slot so later requirements cannot silently remove it.
   candidates=[p for p,v in selected.items()if feature in _semantic(semantic,infos[v])['features']]
  else:candidates=list(pool)
  candidates.sort(key=lambda p:(p not in anchored,len([v for v in pool[p]if feature in _semantic(semantic,infos[v])['features']]),p))
  accepted=False
  for p in candidates:
   needed=anchored.get(p,set())|{feature};trial={q:list(vs)for q,vs in pool.items()}
   for q,fs in {**anchored,p:needed}.items():trial[q]=[v for v in trial[q]if fs<=_semantic(semantic,infos[v])['features']]
   if not trial[p]or _matching(trial,infos)is None:continue
   test=_solve(blueprint,infos,semantic,profile,trial,rng=rng)
   if test is not None and fallbacks(test)==minimum_fallbacks:selected=test;anchored[p]=needed;accepted=True;break
  if not accepted:waived.append(feature)
 features=collections.Counter(f for v in selected.values()for f in _semantic(semantic,infos[v])['features'])
 return selected,{'ready':True,'policyVersion':policy()['version'],'policyDigest':policy_digest(),'sourceIndependentYears':profile.get('independentYears',[]),'requestedPresence':targets,'presenceCounts':dict(features),'unavailablePresence':waived,'fallbackCount':fallbacks(selected),'topicCounts':dict(collections.Counter(infos[v]['topicKey']for v in selected.values())),'levels':[{'position':p,'preferred':slots[p]['level'],'selected':infos[v]['practiceLevel']}for p,v in sorted(selected.items())]}
