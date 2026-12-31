"""Recount all six validation folds. Only training sources A/B/C and development."""
import numpy as np,sys,json
from pathlib import Path
X=Path(__file__).resolve().parents[1]
def cal(v,fix):
    s=np.unique(v.reshape(-1))
    candidates=np.r_[s[0]-1,(s[1:]+s[:-1])/2,s[-1]+1]
    result=[]
    for threshold in candidates:
        lo,hi=((v>=threshold)&fix[:,None]).T
        if lo.sum()*15<=len(lo):
            result.append(((~lo&hi).sum(),-lo.sum(),hi.sum(),-abs(threshold),threshold))
    return float(max(result)[-1])
def measure(s,act,thr):
    fix,hold=(np.asarray(act)>=0).T
    l,h=((s>=thr)&fix[:,None]).T
    return dict(pairs=int((~l&h).sum()),extra=int(l.sum()),miss=int((~h).sum()),
                ordered=int((s[:,0]<s[:,1]).sum()),hold=int(((s>=thr)&hold[:,None]).sum()))
def main():
    c=json.load(open(X/'local/comparison.json'))
    results={}
    for step in (1,2,3):
        part={}
        for seed in [819,820]:
            for f in 'ABC':
                k=str(seed)+f;data=json.load(open(X/f'logs/{k}.json'))
                assert data['seed']==seed and data['fold']==f
                epoch=data['epochs'][step-1]; assert epoch['epoch']==step
                v=np.array(epoch['logits']);assert v.shape==(124,2) and np.isfinite(v).all()
                d=np.asarray(c[f]['dev_action'])
                thr=cal(v[:60],d[:,0]>=0)
                hit=measure(v[60:],c[f]['test_action'],thr)
                part[k]=dict(**hit,threshold=thr,elapsed_ms=epoch['elapsed_ms'],dev=measure(v[:60],d,thr),loss=epoch['loss'])
                if f=='B':
                    part[k]['exclude_tb013_for_diagnosis']=measure(np.delete(v[60:],12,axis=0),np.delete(c[f]['test_action'],12,axis=0),thr)
        results[step]=part
    best=max(results,key=lambda step:(min(v['pairs'] for v in results[step].values()),sum(v['pairs'] for v in results[step].values()),-sum(v['elapsed_ms'] for v in results[step].values())))
    part=results[best];base={field:sum(c[f][field] for f in 'ABC') for field in ('pairs','extra','miss')}
    totals={seed:{field:sum(v[field] for k,v in part.items() if k.startswith(str(seed))) for field in ('pairs','extra','miss')} for seed in (819,820)}
    gates={'floor':all(v['pairs']>=32 for v in part.values()),'risk':all(v['extra']<=6 for v in part.values()),'both_seeds':all(v['pairs']>base['pairs'] for v in totals.values())}
    print(json.dumps(dict(epoch=best,baseline=base,totals=totals,fold_gates=gates,results=results),indent=2))
if __name__=='__main__':main()
