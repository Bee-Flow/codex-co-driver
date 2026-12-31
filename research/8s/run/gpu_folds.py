"""Colab cross-validation. Run from a fresh isolated staging folder with tokens.json, bge.safetensors and net8s.py."""
import torch,time,json,sys
from pathlib import Path
start8s=time.monotonic()
sys.path.insert(0,str(Path.cwd()))
import net8s as s
w8=s.base('bge.safetensors','cuda')
torch.set_num_threads(2)
torch.backends.cuda.matmul.allow_tf32=False
m8=s.cache(w8,'tokens.json','cuda')
import numpy as np
from threadpoolctl import threadpool_limits
outs8={}
def send8(item):
 return json.dumps(item,separators=(',',':'),allow_nan=False)
with threadpool_limits(limits=1):
 for seed in [819,820]:
  for fold in 'ABC':
   runkey=str(seed)+fold
   if time.monotonic()-start8s>1900:raise RuntimeError('guard')
   report=s.fit(w8,m8,fold,seed,3)
   for e in report['epochs']:
    e['logits']=np.round(e['logits'],7).tolist()
   j8=send8(report)
   assert len(j8)<15000
   Path(runkey+'.json').write_text(j8)
   outs8[runkey]=[s.sha(runkey+'.json')[:32],s.sha(runkey+'.json')[32:],len(j8)]
print(json.dumps(dict(records=outs8,elapsed=time.monotonic()-start8s,peak=torch.cuda.max_memory_allocated(),model=torch.cuda.get_device_name(),torch=torch.__version__,layers=2)))
