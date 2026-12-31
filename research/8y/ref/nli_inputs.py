"""Anonymous synthetic premises only, no labels, metadata, real projects or conversations."""
import sys,json,hashlib,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from ledger import facts
from conditions import premise
X=Path(__file__).resolve().parents[1]
def questions():
    for path in ('trial/inputs.jsonl','blind/free.jsonl'):
        for line in (X/path).read_text().splitlines():
            x=json.loads(line)
            recs,_=facts({"project":"p","branch":"b","revision":"r","tasks":x["tasks"]})
            for h,f in recs.values():
                yield [h,f,x['q']]
    for name in ['decisions','positions']:
        for x in json.loads((X/f'refs/{name}.json').read_text()):
            if name=='decisions':
                for k in ('a','b'):yield x[k][:3]
            else:
                for v in x['views']:yield from v
    for line in (X/'training/dev.jsonl').read_text().splitlines():
        x=json.loads(line)
        for k in ['a','b']:yield x[k][:3]
def seq(r):
    h,f,q=r
    cond,neg=premise(h,f,q)
    if cond:return cond,neg,True
    return [f, (q if not h else h)[:340]],False,False
if __name__=='__main__':
    rows=sorted(set(tuple(seq(r)[0]) for r in questions()))
    target=X/'tmp/nli.zip'
    with zipfile.ZipFile(target,'w',8) as a:
        a.writestr('probes.json',json.dumps(rows))
        a.write(X/'src/nli_model.py','nli_model.py')
    print(len(rows),hashlib.sha256(target.read_bytes()).hexdigest(),target.stat().st_size)
