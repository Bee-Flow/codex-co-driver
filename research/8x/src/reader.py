"""Small offline CPU inference API. Text and current focus are the only signals."""
import sys,os,hashlib,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import torch,numpy as np
import intent_model as im
import codec
from pointer import candidate,MISSING

W=Path(__file__).resolve().parents[1]
def read(p):
    return json.loads((W/p).read_text())
def save(p,obj):
    (W/p).write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2)+'\n')

def alternatives(query,records,focus):
    if not isinstance(query,str) or not query.strip() or not records or (focus is not None and focus not in records):
        raise ValueError('invalid active context')
    for key,(h,e) in records.items():
        role='Unbound' if focus is None else 'Active' if key==focus else 'Other'
        yield key,(query,candidate(role,h,e))
    yield None,(query,MISSING)
class Reader:
    def __init__(self):
        torch.set_num_threads(4)
        base=Path(os.environ['VBA'])
        self.tok=im.tokenizer(base/'tokenizer.json')
        self.w=im.b.base(base/'model.safetensors','cpu')
        self.heads={}
    def head(self,name):
        if name not in self.heads:
            f=W/'model'/(name+'.f16')
            sha=''.join(read('logs/'+name[2:]+'.final.json')['sha']) if name.startswith('w_') else read('run/'+('action' if name=='universal' else 'rank')+'.spec.json')['init_sha']
            if im.b.sha(f)!=sha:raise ValueError('checkpoint checksum')
            self.heads[name]=im.from_array(np.fromfile(f,dtype='<f2'))
        return self.heads[name]
    def score(self,name,rows):
        mode='rank' if name.endswith('rank') else 'action'
        seq=[tuple(codec.encode(self.tok,mode,x)) for x in rows]
        order=sorted(dict.fromkeys(seq),key=len)
        z=im.score_rows(self.w,self.head(name),list(map(list,order)),batch=48)[:,0]
        if not np.isfinite(z).all():raise ValueError('nonfinite')
        cache=dict(zip(order,map(float,z)))
        return [cache[k] for k in seq]
    def action(self,rows):return self.score('w_action',rows)
    def choose(self,query,records,focus):
        keys,rows=zip(*alternatives(query,records,focus))
        results=self.score('w_rank',rows)
        top=max(results)
        if results.count(top)>1:return None
        return keys[results.index(top)]
    @torch.inference_mode()
    def dense(self,documents,query=False):
        items=list(dict.fromkeys(documents))
        ids=[self.tok.encode(('Represent this sentence for searching relevant passages: ' if query else '')+s).ids for s in items]
        vectors=[]
        for i in range(0,len(ids),48):
            x,t,m=im.b.inputs(ids[i:i+48],'cpu')
            h=im.b.features(self.w,im.b.embed(self.w,x,t),m,0,12)
            vectors.extend(torch.nn.functional.normalize(h[:,0],dim=1).numpy())
        return dict(zip(items,vectors))
    def parity(self,mode):
        import itertools
        dev=read('run/'+mode+'.json')['dev']
        rows=[r for *_,a,b in itertools.islice(codec.iterate(dev),16) for r in [a,b]]
        z=np.array(self.score('w_'+mode,rows)).reshape(-1,2)
        ref=np.array(read('logs/'+mode+'.final.json')['sample'])
        err=float(abs(z-ref).max())
        return dict(max_abs=err,order_agreement=int(((z[:,0]>z[:,1])==(ref[:,0]>ref[:,1])).sum()),pairs=len(z))
if __name__=='__main__':
    r=Reader()
    for name in sys.argv[1:]:
        a=r.parity(name)
        print(name,a)
        save('logs/'+name+'.parity.json',a)
