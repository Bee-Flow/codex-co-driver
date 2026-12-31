"""Standalone receipt audit. No decision or scoring imports."""
import sys
sys.path.insert(0, ".")
import json, hashlib
from pathlib import Path
from collections import Counter
from recount import source, archived, tier
M=Path("../phase8m.jc1cJYzn")

def read(root):
    h="start"
    rows={}
    for k,r,check in map(json.loads,(root/"receipts.jsonl").open()):
        h=hashlib.sha256(json.dumps([h,k,r],sort_keys=True).encode()).hexdigest()
        assert h==check
        if r is None:
            assert k not in rows
        else:
            assert k in rows and rows[k] is None
            if tier(r)>=0:
                assert r["committed"] and tier(r)==r["rank"]
        rows[k]=r
    assert h==(root/"completed").read_text() and all(rows.values())
    return rows

def baseline():
    rr,fs=source()
    old=archived()
    obs=read(M)
    assert len(obs)==4478 and all(tier(x)>=0 and not x["error"] for x in obs.values())
    prior={}
    fixed=[]
    for i,r in enumerate(rr):
        g=r["instance_id"]
        j=next(j for j in range(1,6) if g in fs[j]["test"])
        q=tier(old[f"{j}/seq/L/{i}"])
        assert q==tier(obs[f"seq/L/{i}"])
        p=prior.get(g,-1)
        prior[g]=q
        if p!=3: continue
        def rec(a):
            v=obs[f"fixed/{a}/{i}"]
            assert v["prev"]==3
            return v
        assert tier(rec("Cap"))==max(2,q)
        c,m,f=[tier(rec(a))==2 for a in ("Cap","M","Free")]
        assert not c or f
        fixed.append(dict(c=c,m=m,f=f,ok=r["target_tier_id"]<3,django=g.rsplit("-",1)[0]=="django__django",risk=rec("M")["risk"],last=r["messages"][-1]["role"]))
    def stat(xs):
        a=list(xs)
        return [len(a),sum(x["ok"] for x in a),sum(not x["ok"] for x in a)]
    out=dict(receipts=len(obs),pairs=Counter(str(tier(x)) for x in obs.values()),fixed=stat(fixed),roles=Counter(x["last"] for x in fixed),
        both=stat(x for x in fixed if x["c"] and x["m"]),
        capOnly=stat(x for x in fixed if x["c"] and not x["m"]),
        mOnly=stat(x for x in fixed if not x["c"] and x["m"]),
        hold=stat(x for x in fixed if not x["c"] and not x["m"]),
        m28=stat(sorted(fixed,key=lambda x:x["risk"])[:28]),
        union=stat(x for x in fixed if x["c"] or x["m"]))
    extra=[x for x in fixed if x["f"] and not x["c"]]
    out.update(freeExtra=stat(extra),outside=stat(x for x in extra if not x["m"]),djangoExtra=stat(x for x in extra if x["django"]))
    other=[x for x in fixed if not x["django"]]
    for scope,b in (("all",fixed),("withoutDjango",other)):
        out[scope]={k:stat(x for x in b if x[k]) for k in ("c","m","f","ok")}
    return out

if __name__=="__main__":
    print(json.dumps(baseline(),indent=2))
