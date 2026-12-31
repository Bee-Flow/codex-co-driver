"""Refit the chosen epoch on all training sources. No held-out exam access."""
import sys,json,time
from pathlib import Path
X=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(X/'run'))
from net8s import *
from select8s import measure,cal
begin=time.monotonic()
w=base(X.parent/'phase8r_en/bge/model.safetensors','cpu')
m=cache(w,X/'tmp/tokens.json','cpu')
epochs=json.load(open(X/'selection.json'))['epoch']
path=X/'local/final.safetensors'
assert not path.exists()
stats=fit(w,m,'all',819,epochs,path)
w.update(load_file(path))
raw=json.load(open(X/'tmp/tokens.json'))[744:]
with torch.no_grad():s=torch.cat([predict(w,raw[i:i+24]) for i in range(0,len(raw),24)]).reshape(-1,2).numpy()
a=np.array(json.load(open(X/'local/comparison.json'))['all']['dev_action'])
original=np.asarray(stats['epochs'][-1]['logits'])
th=cal(original,a[:,0]>=0)
assert ((s>=th)==(original>=th)).all()
result=dict(checkpoint_sha=sha(path),threshold=th,train=stats,dev=measure(s,a,th),
            max_reload_error=float(abs(original-s).max()),elapsed=time.monotonic()-begin)
print(json.dumps({k:v for k,v in result.items() if k!='train'}))
(X/'local/final.json').write_text(json.dumps(result,indent=2))
