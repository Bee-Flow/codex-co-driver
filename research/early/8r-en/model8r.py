"""Small adapters for public pretrained encoders. Receives isolated synthetic examples only."""
import os,math,json,random,time,hashlib
from pathlib import Path
import numpy as np
import torch
from torch import nn
import torch.nn.functional as F
from transformers import AutoModel,AutoTokenizer
from sklearn.linear_model import LogisticRegression
from safetensors.torch import save_file,load_file
MODELS={'mini':'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2','bge':'BAAI/bge-small-en-v1.5'}
def short(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def get_model(k):
 import requests
 path=Path('base_'+k);path.mkdir(exist_ok=True)
 repo=MODELS[k]
 v='5c38ec7c405ec4b44b94cc5a9bb96e735b38267a'
 if k=='mini':
  a=requests.get('https://huggingface.co/api/models/'+repo,timeout=12);a.raise_for_status()
  v=a.json()['sha']
 (path/'revision').write_text(v)
 for file in ('config.json','tokenizer_config.json','special_tokens_map.json','tokenizer.json','model.safetensors'):
  dest=path/file
  if dest.exists():continue
  url='https://huggingface.co/'+repo+'/resolve/'+v+'/'+file
  with requests.get(url,stream=True,timeout=(12,45)) as f:
   if f.status_code==404 and file=='special_tokens_map.json':continue
   f.raise_for_status()
   with (path/'download.tmp').open('wb') as o:
    for s in f.iter_content(2**20):o.write(s)
   os.replace(path/'download.tmp',dest)
 if k=='bge':assert short(path/'model.safetensors')=='3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad'
 return str(path)
def read_dataset(name):
 rows=json.load(open(name))
 assert all(len(s)==6 and s[0] in ('en',) for s in rows)
 return rows
# Input is ordered: earlier goal, current reproduction request, short instruction, report/control.
def labels(data):
 ts=[]; kind=[]; prev=[]
 for lang,g,l,c,f,n in data:
  ts.extend([g,l,c,f,n]);kind.extend([-1,0,1,2,3]);prev.extend([0,1,1,0,0])
 return ts
def arrays(z):
 g,l,c,f,n=z.reshape(-1,5,384).unbind(1)
 return torch.stack((l-.25*g,c-.25*g,f,n),dim=1).reshape(-1,2,2,384)
def head_score(z,W,B):
 a=arrays(z)
 return (a*W[None,:,None,:]).sum(-1)+B[None,:,None]
def fit_head(z):
 X=arrays(z).detach().cpu().numpy()
 W=[];B=[]
 for i in [0,1]:
  clf=LogisticRegression(C=40,solver='liblinear',max_iter=400)
  x=X[:,i,:,:].reshape(-1,384);y=np.tile([0,1] if i==0 else [1,0],len(X))
  clf.fit(x,y)
  W.append(clf.coef_[0]); B.append(clf.intercept_[0])
 return torch.as_tensor(np.array(W),device=z.device,dtype=torch.float),torch.tensor(B,device=z.device,dtype=torch.float)
def rates(t,p):
 mix=np.asarray(p.detach().cpu(),dtype=float)
 out={}
 for lang in ['en']:
  a=mix[[i for i,r in enumerate(t) if lang=='all' or lang==r[0]]]
  if len(a)==0: continue
  l,c,f,n=a.reshape(-1,4).T
  out[lang]=dict(n=len(a),scope_pair=int(((l<0)&(c>=0)).sum()),correct_scope=int((l<0).sum()+(c>=0).sum()),continue_ok=int((f>=0).sum()),hold_ok=int((n<0).sum()),pair=int(((l<0)&(c>=0)&(f>=0)).sum()),miss=int(((f<0)|(c<0)).sum()),unneeded=int(((f>=0)&(l>=0)).sum()))
 return out
class Adapt(nn.Module):
 def __init__(self,k,path,device):
  super().__init__()
  self.k=k
  self.tok=AutoTokenizer.from_pretrained(str(path),local_files_only=True)
  self.net=AutoModel.from_pretrained(str(path),local_files_only=True,use_safetensors=True).to(device).eval().requires_grad_(False)
  self.dev=device
  h=self.net.config.hidden_size
  assert h==384
  self.low=nn.Parameter(torch.randn(2,h,device=device)*.035)
  self.high=nn.Parameter(torch.zeros(h,2,device=device))
  self.active=False
  self.layer=self.net.encoder.layer[-1].attention.output.dense
  self.layer.register_forward_hook(self.add)
 def add(self,module,args,y):
  if self.active:return y+F.linear(F.linear(args[0],self.low),self.high)
  return y
 def encode(self,ts,step=64):
  output=[]
  for i in range(0,len(ts),step):
   a=self.tok(ts[i:i+step],return_tensors='pt',padding=True,truncation=False,verbose=False).to(self.dev)
   if a['input_ids'].shape[1]>128:raise ValueError('input too long')
   z=self.net(**a).last_hidden_state
   m=a['attention_mask'].unsqueeze(-1)
   z=z[:,0] if self.k=='bge' else (z*m).sum(1)/m.sum(1)
   output.append(F.normalize(z,dim=1))
  return torch.cat(output)
def export(name,state):
 # Deliver small tensors as decimal numbers. Quantize at 1e-6 for exact round trips.
 pack={}
 for p,v in state.items():
  assert torch.isfinite(v).all()
  pack[p]=(v.detach().cpu().double()*1000000).round().long().tolist()
 torchmap=unpack(pack)
 save_file(torchmap,name+'.safetensors')
 check=load_file(name+'.safetensors')
 assert all(torch.equal(check[k],v) for k,v in torchmap.items())
 Path(name+'.json').write_text(json.dumps(pack,separators=(',',':')))
 return check
def unpack(pack):
 return {k:(torch.tensor(v,dtype=torch.float64)/1000000).float().contiguous() for k,v in pack.items()}
def paramsum(d):
 h=hashlib.sha256()
 for k in sorted(d):
  h.update(k.encode());h.update(d[k].detach().cpu().float().numpy().tobytes())
 return h.hexdigest()
def seed_all(s):
 random.seed(s);torch.manual_seed(s);np.random.seed(s)
def run(k,path,train,dev,seed=817,device='cuda',name=None):
 seed_all(seed)
 if name is None:name=k+str(seed)
 a0=time.monotonic()
 net=Adapt(k,path,device)
 ztrain=labels(train);zdev=labels(dev)
 start=time.monotonic()
 with torch.no_grad():
  z=net.encode(ztrain);v=net.encode(zdev)
  W,B=fit_head(z)
  plain=rates(dev,head_score(v,W,B))
  orig_logits=head_score(v,W,B)
  initA=net.low.clone()
 target=torch.tensor([[0.,1.],[1.,0.]],device=device)
 W=nn.Parameter(W); B=nn.Parameter(B); net.active=True
 opt=torch.optim.AdamW([{'params':[net.low,net.high],'lr':.004},{'params':[W,B],'lr':.008}],weight_decay=.005)
 results=[]
 for epoch in range(2):
  losses=[]; idx=list(range(len(train)));random.shuffle(idx)
  for off in range(0,len(idx),16):
   rows=[train[j] for j in idx[off:off+16]]
   a=net.encode(labels(rows),80)
   scores=head_score(a,W,B)
   loss=F.binary_cross_entropy_with_logits(scores,target.expand_as(scores))+.28*F.softplus(1.0-scores[:,0,1]+scores[:,0,0]).mean()
   opt.zero_grad(set_to_none=True);loss.backward()
   torch.nn.utils.clip_grad_norm_([net.low,net.high,W,B],2.)
   opt.step();losses.append(loss.item())
  results.append(round(sum(losses)/len(losses),6))
 assert net.high.abs().max().item()>0 and (net.low-initA).norm()>0
 assert not any(v.grad is not None for v in net.net.parameters())
 params=export(name,{'W':W,'B':B,'low':net.low,'high':net.high})
 with torch.no_grad():
  before=head_score(net.encode(zdev),W,B)
  delta=float((net.high@net.low).norm().item())
  expected=before.cpu()
  orig=orig_logits.cpu()
 del net,opt
 # Reload the base and only the independent adapter from disk.
 check=Adapt(k,path,device)
 check.low.data.copy_(params['low']);check.high.data.copy_(params['high']);check.active=True
 with torch.no_grad():
  after=head_score(check.encode(zdev),params['W'].to(device),params['B'].to(device)).cpu()
  err=float((after-expected).abs().max())
  assert err<.001
 if device=='cuda':torch.cuda.synchronize()
 result=dict(name=name,kind=k,seed=seed,model=MODELS[k],device=device,train=len(train),val=len(dev),seconds=round(time.monotonic()-a0,3),loss=results,delta_norm=delta,params=sum(v.numel() for v in params.values()),reload_max=err,unchanged_base=True,frozen=plain,trained=rates(dev,after),flips_on_reload=int(((expected>=0)!=(after>=0)).sum()),eval_delta=float((after-orig).abs().mean()),sample=after[:3].tolist(),tensor_digest=paramsum(params),weight_sha=short(Path(path)/'model.safetensors'),artifact=short(name+'.safetensors'))
 if (Path(path)/'revision').exists():result['revision']=(Path(path)/'revision').read_text()
 if device=='cuda':result.update(gpu=torch.cuda.get_device_name(),peak_MiB=round(torch.cuda.max_memory_allocated()/2**20),torch_version=str(torch.__version__))
 Path(name+'.metrics.json').write_text(json.dumps(result,indent=2))
 return result
