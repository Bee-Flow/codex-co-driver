from pathlib import Path
import sys,json,time,zlib,random,torch
sys.path.insert(0,str(Path(__file__).parent))
from brain import Brain,restore,save,nli_load,train,torch,classify,LABELS,need
def main():
    need()
    rng=random.Random(82265)
    a=json.loads(Path('followup.json').read_text())
    first=Path('../pilot')
    sets=json.loads((first/'sets.json').read_text())
    for k in ('train','dev'):
        sets[k]+=a['added'][k]
        rng.shuffle(sets[k])
    save('sets.json',sets)
    train()
    b=Brain();nt=nli_load()
    test=json.loads((first/'observations.json').read_text())['text']
    phrases=a['unseen']+a['past']+test
    data={}
    for name,p in [('N',first),('R2',Path('.'))]:
        b.p=restore(p/'adapter.f16',b.dev)
        temp=json.loads((p/'fit.json').read_text())['temperature']
        _,mix,n=classify(b,nt,phrases,temp)
        data[name]=torch.stack([mix.argmax(1),torch.round(mix.max(1).values*1000000)],dim=1).long().tolist()
        print(name,len(phrases),n,flush=True)
    save('outcomes.json',data)
    Path('outcomes.z').write_bytes(zlib.compress(json.dumps(data).encode(),9))
if __name__=='__main__':main()
