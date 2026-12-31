"""Train BGE condition adapters without exposing evaluation records."""
import os,sys,json,time,zipfile,runpy,hashlib,shutil
import torch,numpy as np
from pathlib import Path
import train, codec
import intent_model as im
def main():
    # Supply your own train.jsonl and dev.jsonl with matching pins.json.
    def read(name):
        p=Path(name+'.jsonl')
        assert im.b.sha(p)==json.load(open("pins.json"))[name]
        rows=[json.loads(line) for line in p.read_text().splitlines()]
        return [[a[:3],b[:3]] for r in rows for a,b in [sorted([r['a'],r['b']],key=lambda z:-z[3])]]
    tr,va=read('train'),read('dev')
    def part(tok,mode,pairs,device):
        data=[z.ids for z in tok.encode_batch([codec.format_example(mode,x) for pair in pairs for x in pair])]
        assert all(z[0]==101 and z.count(102)==2 for z in data)
        sizes=np.array([len(row) for row in data]).reshape(-1,2).max(1)
        n=int(sizes.max());assert n<=192
        t=np.array([row+[0]*(n-len(row)) for row in data],dtype=np.int32).reshape(-1,2,n)
        return torch.as_tensor(t,device=device),torch.zeros(len(t),dtype=torch.long,device=device),sizes
    train.part=part
    curves=[]
    best=-1
    for limit in [2000,10000,30000]:
        Path('action.json').write_text(json.dumps({'train':tr[:limit],'dev':va}))
        cfg=dict(sha=im.b.sha('action.json'),init_sha=im.b.sha('initial.f16'),seed=81378,batch=64,epochs=2,
                 lr=.00021,eval_every=max(20,limit//200),max_seconds=450)
        Path('action.spec.json').write_text(json.dumps(cfg))
        train.run('action')
        record=json.load(open('action.final.json'))
        record['limit']=limit
        record['curve']=json.load(open('action.curve.json'))
        curves.append(record)
        score=record['selected']['quality']
        if score>best:
            best=score
            shutil.copyfile('action.f16','best.f16')
        train.save('history.json',curves)
        print(limit,record['selected'],flush=True)
        if limit==10000 and score<curves[0]['selected']['quality']-0.01 and record["selected"]["false"]>curves[0]['selected']['false']:break
    print('done',im.b.sha('best.f16'),flush=True)
if __name__=='__main__':main()
