"""Summarise the logged timings. No models or GPU required."""
import json, math, statistics
from pathlib import Path
def read(p):
    return [json.loads(row) for row in Path(p).read_text().splitlines() if row.startswith("{")]
def stats(v):
    return dict(n=len(v),median=round(statistics.median(v),4),
                p95=round(sorted(v)[math.ceil(.95*len(v))-1],4))
lat=read('logs/speed.py.out')
assert all(r["changed"] and r["r_forwards"]==2*int(r["mode"]!="cache") for r in lat)
out={m: stats([r['total_ms'] for r in lat if r['mode']==m]) for m in ['cold','warm','cache']}
data=read('logs/paired')
for arm in ['P','Q']:
    rows=[r for r in data if r['arm']==arm and not r['first_pair']]
    assert len(rows)==43 and all(r['ff']==2 and r['changed']==(arm=='Q') for r in rows)
    out[arm]={'total_ms':stats([r['ms'] for r in rows]),
              'R_ms':stats([r['lat']['R'] for r in rows]),
              'routeLLM_percent_per_call':stats([r['lat']['R']*100/r['ms'] for r in rows])}
print(json.dumps(out,indent=2))
