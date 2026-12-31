"""Fresh training run. No pretrained task heads or fine-tuning weights imported."""
import sys
sys.path.insert(0,'.')
from model8r import *
tr=read_dataset('train_8r.json');d=read_dataset('dev_8r.json')
assert len(tr)==180 and len(d)==60 and all(row[0]=='en' for row in tr+d)
seed_all(817)
m=Adapt('bge','bge','cpu')
with torch.inference_mode():
 W,B=fit_head(m.encode(labels(tr)));export('models/linear',{'W':W,'B':B})
del m
res=run('bge','bge',tr,d,device='cpu',name='models/bge817')
res['revision']='5c38ec7c405ec4b44b94cc5a9bb96e735b38267a'
Path('models/bge817.metrics.json').write_text(json.dumps(res,indent=2))
print(json.dumps(res,indent=2))
