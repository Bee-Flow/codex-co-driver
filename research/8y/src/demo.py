"""An English read-only, two-task 8Y preview. No file or project actions."""
import hashlib
from pathlib import Path
from brain import Brain,restore,classify,nli_load
from policy import decide,split_request,norm
def load_model():
    b=Brain()
    if hashlib.sha256(Path('adapter.f16').read_bytes()).hexdigest()!='007906639a478ee226dbb6ead815ec09bdd2f7e0d77021d6075de39a95b3ab08':
        raise ValueError('Adapter integrity check failed')
    b.p=restore('adapter.f16',b.dev)
    return b,nli_load()
def preview(b,net,feature,other,history,other_history,message,anchor=None,checks='fresh',review='approved',probe='unknown',enabled=False):
    if not feature.strip() or not other.strip() or feature.casefold()==other.casefold() or not message.strip():raise ValueError('Provide two distinct tasks and an English message.')
    def task(n,h,on):return dict(name=n,enabled=on,checks=checks,review=review,history=[s.strip() for s in h.split('|') if s.strip()])
    tasks={'A':task(feature,history,enabled),'B':task(other,other_history,False)}
    parts=split_request(message,[feature,other])
    obs=dict(tasks=tasks,anchor=anchor,focus=None,need=0,limit=1,stale_scope=False)
    ts=list(dict.fromkeys(norm(s,obs) for s in parts+tasks['A']['history']+tasks['B']['history']))
    p,n,k=classify(b,net,ts,.6)
    lut={s:[[int(probs.argmax()),round(float(probs.max()),6)] for probs in (pp,nn)] for s,pp,nn in zip(ts,p,n)}
    outputs=[]
    for part in parts:
        d=decide(dict(obs,q=part),'N',lut,lambda _:probe)
        d['feature']=tasks[d['task']]['name'] if d['task'] else None
        outputs.append(d)
    return outputs
