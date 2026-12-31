"""Reproducible English paired training. All operations use observable text only."""
import os,math,random,json,time,hashlib
from pathlib import Path
import numpy as np
import torch
from torch.nn import functional as F
from safetensors.torch import load_file,save_file
from sklearn.linear_model import LogisticRegression

BASE_SHA='3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad'
TOKEN_SHA='4414d18378920db1643f141586aa130c1ab426b4d224a023e070488672d168fa'
def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for t in iter(lambda:f.read(2**20),b''):h.update(t)
    return h.hexdigest()
def base(p,dev):
    assert sha(p)==BASE_SHA
    return load_file(str(p),device=dev)
def inputs(rows,dev):
    n=max(map(len,rows));assert n<=384
    ids=torch.tensor([v+[0]*(n-len(v)) for v in rows],device=dev)
    parts=(ids==102).long().cumsum(1)-(ids==102).long()
    mask=ids>0
    return ids,parts*mask,mask
def ln(x,w,k):
    return F.layer_norm(x,(384,),w[k+'.weight'],w[k+'.bias'],eps=1e-12)
def proj(x,w,k):
    return F.linear(x,w[k+'.weight'],w[k+'.bias'])
def embed(w,ids,t):
    y=w['embeddings.word_embeddings.weight'][ids]+w['embeddings.token_type_embeddings.weight'][t]
    return ln(y+w['embeddings.position_embeddings.weight'][:ids.shape[1]],w,'embeddings.LayerNorm')
def block(w,x,mask,i):
    b,n,d=x.shape
    p=f'encoder.layer.{i}.'
    q,k,v=[proj(x,w,p+'attention.self.'+a).view(b,n,12,32).transpose(1,2) for a in ('query','key','value')]
    out=F.scaled_dot_product_attention(q,k,v,attn_mask=mask[:,None,None,:],dropout_p=0.)
    h=out.transpose(1,2).reshape(b,n,d)
    u=ln(x+proj(h,w,p+'attention.output.dense'),w,p+'attention.output.LayerNorm')
    a=F.gelu(proj(u,w,p+'intermediate.dense'))
    return ln(u+proj(a,w,p+'output.dense'),w,p+'output.LayerNorm')
def features(w,x,mask,lo=0,hi=12):
    for i in range(lo,hi):x=block(w,x,mask,i)
    return x
def vectors(w,x,m):
    return F.normalize(features(w,x,m,10,12)[:,0],dim=1)
def estimate(w,x,m):
    return proj(vectors(w,x,m),w,'head').squeeze(-1)
def predict(w,rows):
    ids,t,m=inputs(rows,w['head.weight'].device)
    return estimate(w,features(w,embed(w,ids,t),m,0,10),m)
def cache(w,raw,dev):
    assert sha(raw)==TOKEN_SHA
    rows=json.loads(Path(raw).read_text()); assert len(rows)==864
    ids,t,m=inputs(rows,dev)
    with torch.no_grad():
        x=torch.cat([features(w,embed(w,ids[i:i+32],t[i:i+32]),m[i:i+32],0,10) for i in range(0,len(ids),32)])
        z=torch.cat([vectors(w,x[i:i+32],m[i:i+32]) for i in range(0,len(ids),32)]).cpu().numpy()
    assert np.isfinite(z).all()
    return x,m,z
def expand(fams):return [v for i in fams for v in (2*i,2*i+1)]
def fit(w,mat,fold,seed,epochs,save=None):
    """Old genuine source families are sampled as a unit. One of four variants per epoch."""
    x,m,z=mat;dev=x.device
    random.seed(seed);np.random.seed(seed);torch.manual_seed(seed)
    held=[] if fold=='all' else list(range(180+64*'ABC'.index(fold),244+64*'ABC'.index(fold)))
    new=[i for i in range(180,372) if i not in held]
    fams=list(range(180))+new
    train=expand(fams)
    # Scope head starts at a regularized, within-fold solution. No control or evaluation examples.
    clf=LogisticRegression(C=40,solver='liblinear',max_iter=400,random_state=seed)
    clf.fit(z[train],np.tile([0,1],len(fams)),sample_weight=np.repeat([.25]*180+[1.]*len(new),2))
    t={k:v.detach().clone().requires_grad_() for k,v in w.items() if k.startswith(('encoder.layer.10.','encoder.layer.11.'))}
    body=list(t.values()); assert len(body)==32
    for name,val in [('weight',clf.coef_),('bias',clf.intercept_)]:
        t['head.'+name]=torch.tensor(val,dtype=torch.float32,device=dev,requires_grad=True)
    opt=torch.optim.AdamW([{'params':body,'lr':.00002},{'params':[t['head.weight'],t['head.bias']],'lr':.0002}],weight_decay=.01,foreach=False)
    report=[]
    for epoch in range(epochs):
        order=[4*i+(seed+i+epoch)%4 for i in range(45)]+new
        random.shuffle(order)
        loss_sum=0.
        for j in range(0,len(order),16):
            ix=expand(order[j:j+16])
            scores=estimate(t,x[ix],m[ix]).reshape(-1,2)
            labels=torch.zeros_like(scores);labels[:,1]=1.
            loss=F.binary_cross_entropy_with_logits(scores,labels)+.25*F.softplus(scores[:,0]-scores[:,1]).mean()
            opt.zero_grad(set_to_none=True);loss.backward()
            torch.nn.utils.clip_grad_norm_(list(t.values()),1.,error_if_nonfinite=True)
            opt.step()
            loss_sum+=loss.detach().item()*len(scores)
        ix=expand(list(range(372,432))+held)
        with torch.no_grad():
            start=time.monotonic()
            pred=torch.cat([estimate(t,x[ix[j:j+32]],m[ix[j:j+32]]) for j in range(0,len(ix),32)])
            assert torch.isfinite(pred).all()
            record=dict(epoch=epoch+1,loss=round(loss_sum/len(order),6),logits=pred.reshape(-1,2).cpu().tolist(),
                        elapsed_ms=round(1000*(time.monotonic()-start),3))
            report.append(record)
    assert any(not torch.equal(p,w[k]) for k,p in t.items() if k.startswith('encoder.layer.10.'))
    assert any(not torch.equal(p,w[k]) for k,p in t.items() if k.startswith('encoder.layer.11.'))
    if save is not None:save_file({k:v.detach().contiguous().cpu() for k,v in t.items()},str(save))
    return dict(seed=seed,fold=fold,families=45+len(new),trainable=sum(v.numel() for v in t.values()),epochs=report)
