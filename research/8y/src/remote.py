"""Run in a disposable GPU directory. No primary or stress labels in this folder."""
import sys,json,time,zlib,hashlib,zipfile,collections
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from brain import Brain,restore,save,nli_load,classify,LABELS,im,torch,np
from ledger import turn,history,fact
from route import propose
from policy import norm
import codec
def classify_dev(b,nt,t):
    dev=json.loads(Path('sets.json').read_text())['dev']
    p,n,k=classify(b,nt,[x[0] for x in dev],t)
    y=torch.tensor([LABELS.index(x[1]) for x in dev],device=b.dev)
    a,c=[int(v.argmax(1).eq(y).sum()) for v in (p,n)]
    return dict(p=a,n=c,count=len(dev),selected='N' if c>a else 'P',nli=k)
def legacy(b,rows):
    state=[];docs=[];queries=[];triples=[]
    for x in rows:
        rec,focus=turn(dict(q=x['q'],tasks=x['tasks'],project='synthetic',branch='main',revision='active',focus=x['focus']))
        q=x['q'];state.append((q,rec,focus))
        for t in rec.values():
            h,f=history(t),fact(t)
            triples.append((h,f,q))
            docs.append(h+' '+f);queries.append(q)
    d=b.dense(docs);qv=b.dense(queries,True)
    with torch.inference_mode():
        sims=(torch.stack([d[i] for i in docs])*torch.stack([qv[i] for i in queries])).sum(1)
        assert torch.isfinite(sims).all()
        pair=iter(sims.tolist())
    pp=im.from_array(np.fromfile('w_action.f16',dtype='<f2'),b.dev)
    batch=[codec.encode(b.tok,'action',row) for row in triples]
    old=iter(im.score_rows(b.w,pp,batch,batch=96)[:,0].tolist())
    out=[]
    for q,ts,foc in state:
        heads={'sim':{k:next(pair) for k in ts},'w_action':{k:next(old) for k in ts}}
        res=propose('C',q,ts,foc,heads,{})
        out.append([res['task'],int(res['edit']),res['why']])
    return out,sum(map(len,batch))
def compact(p,n):
    return [[int(i),round(c,6)] for i,c in zip(p.argmax(1).tolist(),p.max(1).values.tolist())],[[int(i),round(c,6)] for i,c in zip(n.argmax(1).tolist(),n.max(1).values.tolist())]
def main():
    start=time.monotonic()
    b=Brain();b.p=restore('adapter.f16',b.dev)
    fit=json.loads(Path('fit.json').read_text());temp=fit['temperature']
    assert hashlib.sha256(Path('adapter.f16').read_bytes()).hexdigest()==fit['adapter_sha256']
    nt=nli_load()
    print('DeBERTa GPU loaded',flush=True)
    choice=classify_dev(b,nt,temp);save('selection.json',choice);print(choice,flush=True)
    # No evaluation data loaded before dev choice.
    test=json.loads(Path('observations.json').read_text())
    rows=test['rows'];text=test['text']
    p,n,k=classify(b,nt,text,temp)
    a,c=compact(p,n)
    repeat=[]
    for _ in range(2):
        p2,n2,_=classify(b,nt,text[:96],temp)
        repeat.append([int(p2.argmax(1).ne(p[:96].argmax(1)).sum()),int(n2.argmax(1).ne(n[:96].argmax(1)).sum())])
    print('scored',len(text),'nli',k,flush=True)
    ref,tokens=legacy(b,rows)
    print('legacy',len(ref),flush=True)
    # Warm model time, including tokenizer and device synchronization, excluding transport.
    speed=[]
    for i in range(105):
        torch.cuda.synchronize();t=time.monotonic()
        b.logits([text[i%len(text)]])
        torch.cuda.synchronize();speed.append((time.monotonic()-t)*1000)
    meta=dict(seconds=time.monotonic()-start,device=torch.cuda.get_device_name(0),text_count=len(text),
         bge_tokens=sum(len(x) for x in b.encoded(text)),legacy_tokens=tokens,nli_rows=k,nli_pairs=8*k,dev=choice,
         flips=repeat,p50=float(np.percentile(speed[5:],50)),p95=float(np.percentile(speed[5:],95)),
         peak_bytes=torch.cuda.max_memory_allocated(),version=torch.__version__)
    print(meta,flush=True)
    bundle=dict(meta=meta,reference=ref,acts=list(zip(a,c)))
    Path('pred.z').write_bytes(zlib.compress(json.dumps(bundle,separators=(',',':'),allow_nan=False).encode(),9))
    print('done',Path('pred.z').stat().st_size,flush=True)
if __name__=='__main__':main()
