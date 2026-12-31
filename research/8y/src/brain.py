"""English speech acts on GPU, portable synthetic-data experiment."""
from pathlib import Path
import math,sys,hashlib,time,json,random
sys.path.insert(0,str(Path(__file__).resolve().parent))
import torch
import numpy as np
from torch.nn import functional as F
import intent_model as im
from net8s import inputs,embed,features,base
LABELS=('assign','continue','status','advice','stop','keep','reopen','consider')
HYP=('The user requests enabling this feature now.','The user wants the previous work to continue.',
     'The user wants to know the current progress of work.','The user is asking for an explanation or a plan.',
     'The user is withdrawing the request or pausing work on this feature.',
     'The user wants this feature to stay disabled without changes.',
     'The user explicitly lifts an earlier hold and asks to resume this work.',
     'The user is considering an idea without committing to it.')
def need():
    if not torch.cuda.is_available():raise RuntimeError('GPU required. No CPU fallback.')
    torch.backends.cuda.matmul.allow_tf32=False
    torch.manual_seed(81491)
    return 'cuda:0'
def layers(device):
    p=im.init(device)
    p['out.weight']=torch.randn(len(LABELS),384,device=device).mul_(.014).requires_grad_()
    p['out.bias']=torch.zeros(len(LABELS),device=device,requires_grad=True)
    return p
def restore(path,device):
    p=layers(device);a=np.fromfile(path,dtype='<f2'); n=0
    for k,v in p.items():
        p[k]=torch.as_tensor(a[n:n+v.numel()].astype('float32'),device=device).reshape(v.shape)
        n+=v.numel()
    assert n==len(a) and all(t.is_cuda for t in p.values())
    return p
class Brain:
    def __init__(self):
        self.dev=need()
        self.w=base('bge.safetensors',self.dev)
        self.tok=im.tokenizer('tokenizer.json')
        self.p=None
    def encoded(self,texts):
        ids=[t.ids for t in self.tok.encode_batch(list(texts))]
        assert all(1<len(t)<=384 for t in ids)
        return ids
    def run(self,x,fit=False):
        assert x.is_cuda
        m=x.ne(0);zero=torch.zeros_like(x)
        with torch.no_grad():
            h=features(self.w,embed(self.w,x,zero),m,0,im.LAYERS[0])
        z=features(im.combine(self.w,self.p),h,m,im.LAYERS[0],12)
        avg=(z*m.unsqueeze(-1)).sum(1)/m.sum(1,keepdim=True)
        v=F.normalize(z[:,0].float()+avg.float(),dim=1)*math.sqrt(384)
        return F.linear(F.dropout(v,.12,training=fit),self.p['out.weight'],self.p['out.bias'])
    @torch.inference_mode()
    def logits(self,rows):
        ids=self.encoded(rows)
        return torch.cat([self.run(inputs(ids[j:j+128],self.dev)[0]) for j in range(0,len(ids),128)])
    @torch.inference_mode()
    def dense(self,txt,queries=False):
        docs=list(dict.fromkeys(txt))
        ids=self.encoded([('Represent this sentence for searching relevant passages: ' if queries else '')+s for s in docs])
        z=[]
        for i in range(0,len(ids),128):
            x,t,m=inputs(ids[i:i+128],self.dev)
            z.append(F.normalize(features(self.w,embed(self.w,x,t),m,0,12)[:,0],dim=1))
        return dict(zip(docs,torch.cat(z).unbind()))
def save(n,r):Path(n).write_text(json.dumps(r,allow_nan=False))
def train():
    b=Brain(); d=b.dev; b.p=layers(d)
    sets=json.loads(Path('sets.json').read_text())
    tr,va=sets['train'],sets['dev']
    y=torch.tensor([LABELS.index(i[1]) for i in tr],device=d)
    gold=torch.tensor([LABELS.index(i[1]) for i in va],device=d)
    ids=b.encoded([i[0] for i in tr])
    x=inputs(ids,d)[0]
    groups=[torch.where((x.ne(0).sum(1)>lo)&(x.ne(0).sum(1)<=hi))[0] for lo,hi in zip((0,16,32,64,128),(16,32,64,128,384))]
    weights=torch.bincount(y).float().reciprocal()
    assert torch.isfinite(weights).all()
    weights=weights/weights.mean()
    opt=torch.optim.AdamW(b.p.values(),lr=.00065,weight_decay=.015)
    bs=128;epochs=4
    total=epochs*sum(math.ceil(len(g)/bs) for g in groups)
    step=0;best=None;start=time.time();report=[]
    opt.zero_grad(set_to_none=True)
    for epoch in range(epochs):
        batches=[(ix[i:i+bs],n) for g,n in zip(groups,(16,32,64,128,384)) for ix in [g[torch.randperm(len(g),device=d)]] for i in range(0,len(g),bs)]
        random.Random(8012+epoch).shuffle(batches)
        for ix,n in batches:
            step+=1
            lr=.00065*min(1,step/max(1,.07*total))*(.2+.8*.5*(1+math.cos(math.pi*step/total)))
            opt.param_groups[0]['lr']=lr
            pred=b.run(x[ix,:n],True)
            loss=F.cross_entropy(pred,y[ix],weight=weights,label_smoothing=.018)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(list(b.p.values()),1.,error_if_nonfinite=True)
            opt.step();opt.zero_grad(set_to_none=True)
        with torch.no_grad():
            val=b.logits([r[0] for r in va]);acc=(val.argmax(1)==gold).float().mean().item()
            ce=F.cross_entropy(val,gold).item()
            record={'epoch':epoch+1,'steps':step,'accuracy':acc,'loss':ce,'s':round(time.time()-start,3)}
            report.append(record)
            if best is None or (acc,-ce)>best:
                best=(acc,-ce);im.arr(b.p).tofile('adapter.f16');selected=epoch+1
            print(record,flush=True)
    assert total==step
    b.p=restore('adapter.f16',d)
    with torch.inference_mode():
        val=b.logits([r[0] for r in va])
        ts=[.6,.8,1.,1.25,1.5,2.]
        temp=min(ts,key=lambda t:F.cross_entropy(val/t,gold).item())
        p=(val/temp).softmax(1)
        cm=torch.bincount(8*gold+p.argmax(1),minlength=64).view(8,8).tolist()
    obj=dict(train=len(tr),dev=len(va),epochs=epochs,batches=step,device=torch.cuda.get_device_name(0),
          torch=str(torch.__version__),temperature=temp,selected=selected,dev_cm=cm,
          tokenizer_tokens=int(x.ne(0).sum())*epochs,trainable=sum(t.numel() for t in b.p.values()),
          elapsed=time.time()-start,history=report,adapter_sha256=hashlib.sha256(Path('adapter.f16').read_bytes()).hexdigest())
    save('fit.json',obj)
    print('fit ready',len(tr),len(va),selected,temp,flush=True)
def nli_load():
    from transformers import AutoModelForSequenceClassification,AutoTokenizer
    d=need();model='cross-encoder/nli-deberta-v3-small'
    kw=dict(revision='fa2804872c3b4bd748f38c0185cc85775361e735')
    tok=AutoTokenizer.from_pretrained(model,**kw)
    net=AutoModelForSequenceClassification.from_pretrained(model,**kw,use_safetensors=True).to(d).eval()
    labels={int(k):v.lower() for k,v in net.config.id2label.items()}
    assert labels[1]=='entailment' and labels[0]=='contradiction'
    return tok,net
@torch.inference_mode()
def classify(b,nt,rows,t):
    logits=b.logits(rows);p=(logits/t).softmax(-1)
    ix=torch.where(p.max(1).values<.92)[0]
    mix=p.clone()
    if len(ix):
        tok,net=nt; vals=[]
        pairs=[(rows[i],hyp) for i in ix.tolist() for hyp in HYP]
        for j in range(0,len(pairs),80):
            z=pairs[j:j+80]
            enc=tok([x[0] for x in z],[x[1] for x in z],padding=True,truncation=True,max_length=384,return_tensors='pt').to(b.dev)
            vals.append(net(**enc).logits.float().softmax(-1))
        zz=torch.cat(vals).reshape(-1,8,3)
        score=zz[:,:,1]-zz[:,:,0]
        mix[ix]=((p[ix]+1e-8).log()+1.65*score).softmax(-1)
    assert torch.isfinite(mix).all()
    return p,mix,len(ix)
if __name__=='__main__':train()
