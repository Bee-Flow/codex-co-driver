"""Compute encoder scores without any evaluation targets. No threshold tuning."""
import json,sys,os,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import numpy as np
from reader import Reader,alternatives,im
from ledger import facts
X=Path(__file__).resolve().parents[1]
def inputs():
    for name in ('trial/inputs.jsonl','blind/free.jsonl'):
        for line in (X/name).read_text().splitlines():
            row=json.loads(line)
            yield {k:row[k] for k in ('id','tasks','focus','q')} | {'revision':row.get('revision','observed'),'project':row.get('project','transfer'),'branch':'main'}
def raw():
    for x in inputs():
        data,focus=facts(x)
        yield x['id'],x['q'],data,focus
def compute(r,rows,name):
    t=time.monotonic()
    def note(s):print(s,round(time.monotonic()-t,2),flush=True)
    split=[(key,k,v+[q]) for key,q,data,focus in rows for k,v in data.items()]
    out={key:dict(sim={},observed={},w_action={}) for key,_,_,_ in rows}
    if name=='base':
        a=[(key,k or '?',pair) for key,q,data,focus in rows for k,pair in alternatives(q,data,focus)]
        z=r.score('w_rank',[i[-1] for i in a]);note('rank')
        for (key,k,_),v in zip(a,z):out[key]['observed'][k]=float(v)
        ds=r.dense([' '.join(z[:-1]) for key,k,z in split]);qs=r.dense([v[-1] for key,k,v in split],True);note('similarity')
        for key,k,v in split:out[key]['sim'][k]=float(ds[' '.join(v[:-1])]@qs[v[-1]])
    z=r.score('w_action',[i[-1] for i in split]);note('action')
    for (key,k,_),v in zip(split,z):out[key]['w_action'][k]=float(v)
    return out
def loadx():
    r=Reader()
    r.heads['w_action']=im.from_array(np.fromfile(X/'model/best.f16',dtype='<f2'))
    return r
def legacy(r):
    get=lambda name:json.loads((X/'refs'/name).read_text())
    rows=get('decisions.json')
    old=[x[k][:3] for x in rows for k in ('a','b')]
    pos=[v for x in get('positions.json') for pair in x['views'] for v in pair]
    th=get('threads.json')+get('confirm_predictions.json')
    t=[x[k]+[x['q']] for x in th for k in ('A','B')]
    for name,inp in [('old',old),('pos',pos),('th',t)]:
        print(name,len(inp),flush=True)
        a=r.score('w_action',inp)
        (X/f'trial/{name}.json').write_text(json.dumps(list(map(float,a))))
if __name__=='__main__':
    mode=sys.argv[1]
    model=Reader() if mode=='base' else loadx()
    if mode=='legacy':legacy(model)
    else:
        vals=list(raw())
        assert len(set(x[0] for x in vals))==len(vals)
        (X/f'trial/{mode}.json').write_text(json.dumps(compute(model,vals,mode)))
