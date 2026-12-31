"""Private 8S implementation. The decision uses one current trajectory only."""
from pathlib import Path
from functools import lru_cache
import sys,math,json
import numpy as np
from tokenizers import Tokenizer
X8=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(X8/'run'))
import net8s as s
@lru_cache(maxsize=1)
def assets():
    root=X8/'local'
    path=root/'final.safetensors'
    info=json.load(open(root/'final.json'))
    assert s.sha(path)==info['checkpoint_sha']
    tok=Tokenizer.from_file(str(X8/'eval/bge/tokenizer.json'));tok.no_truncation();tok.no_padding()
    w=s.base(X8/'eval/bge/model.safetensors','cpu')
    heads=np.load(root/'heads.npz',allow_pickle=False)
    assert s.sha(root/'heads.npz')=='df8929bb89175aeab549d68db8692e017525842260159022d9814ec255e310a3'
    t=dict(w);update=s.load_file(path)
    assert len(update)==34 and all(k.startswith(('encoder.layer.10.','encoder.layer.11.','head.')) for k in update)
    t.update(update)
    return tok,w,t,heads['W'],heads['B'],float(heads['threshold'].item()),float(info['threshold'])
def scores(arm,goal,change,question):
    if arm not in ('S','LinS') or not all(isinstance(t,str) and t.strip() and len(t)<=4096 for t in (goal,change,question)):
        raise ValueError('bad input')
    tok,w,t,W,B,lt,st=assets()
    raw=[tok.encode(q).ids for q in ([question] if arm=='S' else [question,goal,change])]
    if any(len(q)>128 or q.count(102)!=1 for q in raw):raise ValueError('unscorable input')
    with s.torch.inference_mode():
        ids,tt,m=s.inputs(raw,'cpu')
        v=s.F.normalize(s.features(w,s.embed(w,ids,tt),m)[:,0],dim=1).numpy()
        act=float(v[0]@W[1]+B[1])
        if arm=='S':
            pair=tok.encode(goal,change).ids
            if len(pair)>192 or pair.count(102)!=2:raise ValueError('unscorable history')
            scope=float(s.predict(t,[pair])[0])-st
        else:scope=float((v[2]-.25*v[1])@W[0]+B[0])-lt
    if not (math.isfinite(scope) and math.isfinite(act)): raise ValueError('nonfinite model margin')
    return scope,act
