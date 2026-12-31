"""GPU-only offline execution of the frozen 8X BGE paths. No CPU fallback.
Run in the unzipped gpu8x folder, with bge.safetensors and tokenizer.json there.
No training or permission to write project files.
"""
import json,sys,time,zlib,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import torch,numpy as np
from torch.nn import functional as F
import intent_model as im
import codec
from ledger import turn,history,fact
from pointer import candidate,MISSING
from route import propose
class GPU:
    def __init__(self):
        if not torch.cuda.is_available():
            raise SystemExit('GPU unavailable. No CPU fallback.')
        self.dev='cuda:0'
        torch.backends.cuda.matmul.allow_tf32=False
        self.tok=im.tokenizer('tokenizer.json')
        self.w=im.b.base('bge.safetensors',self.dev)
        self.head={}
        for name,sha in json.loads(Path('adapters.json').read_text()).items():
            f=name+'.f16'
            if im.b.sha(f)!=sha:raise ValueError(name)
            self.head[name]=im.from_array(np.fromfile(f,dtype='<f2'),self.dev)
        assert all(t.is_cuda for d in [self.w,*self.head.values()] for t in d.values())
    def score(self,h,items):
        mode='rank' if h=='w_rank' else 'action'
        seq=[tuple(codec.encode(self.tok,mode,x)) for x in items]
        unique=sorted(dict.fromkeys(seq),key=len)
        z=im.score_rows(self.w,self.head[h],list(map(list,unique)),batch=48)[:,0]
        if not np.isfinite(z).all():raise ValueError('bad logits')
        tab=dict(zip(unique,map(float,z)))
        return [tab[x] for x in seq]
    def dense(self,documents,query=False):
        items=list(dict.fromkeys(documents))
        ids=[self.tok.encode(('Represent this sentence for searching relevant passages: ' if query else '')+s).ids for s in items]
        vectors=[]
        for i in range(0,len(ids),48):
            x,t,m=im.b.inputs(ids[i:i+48],self.dev)
            h=im.b.features(self.w,im.b.embed(self.w,x,t),m,0,12)
            vectors.extend(F.normalize(h[:,0],dim=1).unbind())
        return dict(zip(items,vectors))
    @torch.inference_mode()
    def infer(self,rows,modes):
        inputs=[];flat=[];rank=[]
        for i,x in enumerate(rows):
            ts,focus=turn(x)
            q=x['q']
            inputs.append((q,ts,focus))
            for k,t in ts.items():
                a,b=history(t),fact(t)
                flat.append((i,k,[a,b,q]))
                if 'A' in modes:
                    role='Unbound' if focus is None else 'Active' if k==focus else 'Other'
                    rank.append((i,k,(q,candidate(role,a,b))))
            if 'A' in modes:rank.append((i,'?',(q,MISSING)))
        o=[dict(observed={},sim={},w_action={},adapter={}) for r in rows]
        if rank:
            for (i,k,_),v in zip(rank,self.score('w_rank',[e[2] for e in rank])):o[i]['observed'][k]=v
        docs=[' '.join(x[:2]) for _,_,x in flat]
        queries=[x[2] for _,_,x in flat]
        dv=self.dense(docs);qv=self.dense(queries,True)
        sims=(torch.stack([dv[d] for d in docs])*torch.stack([qv[q] for q in queries])).sum(dim=1)
        if not bool(torch.isfinite(sims).all()):raise ValueError('bad embedding')
        for (i,k,_),v in zip(flat,sims.tolist()):o[i]['sim'][k]=v
        for key,head in [('w_action','w_action'),('adapter','best')]:
            if key=='adapter' and 'E' not in modes:continue
            for (i,k,_),v in zip(flat,self.score(head,[e[2] for e in flat])):o[i][key][k]=v
        def call(m,i,q,t,f):
            a=propose(m,q,t,f,o[i],{})
            assert not a['can_write']
            return [a['task'],a['edit'],a['why']]
        return [[call(m,i,*inp) for m in modes] for i,inp in enumerate(inputs)]
def main():
    dataset=json.loads(Path('requests.json').read_text())
    model=GPU()
    meta=dict(device=torch.cuda.get_device_name(0),torch=str(torch.__version__),hip=torch.version.hip,cuda=torch.version.cuda,
        gpu_only_tensors=True,dtype=str(next(iter(model.w.values())).dtype),
        embedding_dtype=str(model.w['embeddings.word_embeddings.weight'].dtype),
        projection_dtype=str(model.w['encoder.layer.0.attention.self.query.weight'].dtype))
    def sync():
        torch.cuda.synchronize()
        return time.perf_counter()
    model.infer(dataset['primary'][:4],'C')
    res={}
    for group,rows in dataset.items():
        modes='C' if group=='diagnostic' else 'AFBCE'
        t=sync()
        y=model.infer(rows,modes)
        res[group]=dict(modes=modes,outputs=y,seconds=sync()-t)
        print(group,modes,len(y),round(res[group]['seconds'],4),flush=True)
    records=dataset['primary']
    times=[];warm=[]
    for i in range(125):
        j=(i*47)%len(records)
        t=sync()
        answer=model.infer([records[j]],'C')[0][0]
        elapsed=(sync()-t)*1000
        if i>=5:
            times.append(elapsed);warm.append([j,answer])
    meta.update(p50=float(np.percentile(times,50)),p95=float(np.percentile(times,95)),
        p99=float(np.percentile(times,99)),warm_rows=len(warm),peak_bytes=torch.cuda.max_memory_allocated())
    print(meta,flush=True)
    Path('gpu_results.z').write_bytes(zlib.compress(json.dumps(dict(meta=meta,results=res,warm=warm,times=times),allow_nan=False).encode(),9))
if __name__=='__main__':main()
