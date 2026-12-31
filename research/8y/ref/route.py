"""Side-effect free policy. All identifiers below refer to host tasks, never benchmark rows."""
from conditions import directive,reporting,interpret,goal,clean
from ledger import history,fact
from nli_inputs import seq
import re
def words(t):
    return [s for s in re.findall(r'[a-z0-9]+',clean(t)) if len(s)>1 and s not in 'the for of to in on and or my now it this that task with a our an off add new use go that is then current actually make change please'.split()]
def explicit(query,tasks):
    """Ask the host to confirm a name or an unambiguous exact path, not an embedding."""
    hits=[]
    terms=set(words(query))
    for k,t in tasks.items():
        name=set(words(t['name']))
        if (name and name<=terms) or (t['path'] and t['path'] in query):hits.append(k)
    if len(hits)!=1:return None
    return hits[0]
def winner(sim):
    keys=sorted(sim,key=sim.get,reverse=True)
    return keys[0] if len(keys)==1 or sim[keys[0]]>sim[keys[1]] else '?'
def delta(sim,focus):
    keys=sorted(sim,key=sim.get,reverse=True)
    if len(keys)==1 or sim[keys[0]]-sim[keys[1]]>.095:return keys[0]
    return focus or '?'
def entail(h,f,q,lookup):
    terms,flip,valid=seq((h,f,q))
    if not valid:return None
    probs=lookup.get(tuple(terms))
    if probs is None:return None
    if max(probs[:2])<204:return None
    return bool((probs[1]>probs[0])!=flip)
def propose(mode,q,tasks,focus,outputs,nli):
    answer={'task':None,'edit':False,'why':'clarify','can_write':False,'semantic':False,'source':[]}
    if not clean(q) or not tasks or focus and focus not in tasks:return answer
    sim=outputs['sim']
    if set(sim)!=set(tasks):return answer
    name=explicit(q,tasks)
    selected=delta(sim,focus)
    if mode=='A':selected=winner(outputs['observed'])
    if mode=='F':selected=focus or winner(sim)
    if mode in ('C','D','E'):
        selected=name or selected
        if sum(bool(set(words(t['name']))) and set(words(t['name']))<=set(words(q)) for t in tasks.values())>1: selected='?'
        if re.search(r'\b(either one|which one|the other one|both of them|the two of them)\b',clean(q)) and name is None:selected='?'
    if mode in ('C','D','E') and not name and not focus and not any(set(words(q))&set(words(t['name'])) for t in tasks.values()):selected='?'
    if selected in ('?',None):return answer
    t=tasks[selected]
    answer.update(task=selected,source=t['sources'])
    def hold(reason):
        answer['why']=reason
        return answer
    closed,restricted,desired=interpret(t)
    latest=directive(q)
    if latest=='cancel':closed=True
    if mode=='A':
        if focus!=selected:return hold('binding')
        if t['pending']:return hold('evidence')
    else:
        if closed or t['closed']:return hold('cancelled')
        if restricted or t['restricted'] or latest=='forbid':return hold('restriction')
        if name and selected!=name:return hold('binding')
        if selected!=focus and selected!=name:return hold('binding')
        if t['pending']:return hold('evidence')
        if reporting(q):return hold('report')
    positive=outputs['w_action'][selected]>0
    if mode in ('C','D','E'):
        requested=goal(q)
        if requested is None:requested=desired
        if requested is not None:
            conditional=q if goal(q) is not None else (history(t)+' '+q)
            if requested==t['enabled']:return hold('already')
            # Do not let an uncertain semantic prediction silently override an
            # explicit user or host block. Conditional text needs interpretation.
            if re.search(r'\b(if|unless|provided that|as long as)\b',clean(conditional)) and not re.search(r'\b(if needed|if necessary|if required|if it is not already|if not already)\b',clean(conditional)):
                positive=False
                if mode=='D':
                    y=entail(history(t),fact(t),q,nli)
                    if y is not None:positive=y;answer['semantic']=True
                if mode=='E':positive=outputs['adapter'][selected]>0
            else:
                positive=True
        elif mode=='D':
            y=entail(history(t),fact(t),q,nli)
            if y is not None:positive=y;answer['semantic']=True
        elif mode=='E':positive=outputs['adapter'][selected]>0
    if not positive:return hold('wait')
    answer.update(edit=True,why='suggest')
    return answer
def advise_live(row,model,method='C'):
    """Integrated local advice from a normalized host turn, not an executor."""
    from ledger import turn
    import numpy as np
    if method not in ('C','B','F'):raise ValueError('unsupported local method')
    ts,focus=turn(row)
    q=row['q'];docs={k:history(t)+' '+fact(t) for k,t in ts.items()}
    emb=model.dense(list(docs.values()));query=model.dense([q],True)[q]
    sim={k:float(emb[v]@query) for k,v in docs.items()}
    y=model.action([[history(v),fact(v),q] for v in ts.values()])
    out=propose(method,q,ts,focus,{'sim':sim,'w_action':dict(zip(ts,y))},{})
    return dict(out,revision=row['revision'])
