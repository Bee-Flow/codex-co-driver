"""Diagnostic 8J probability margin decomposition using saved observations only."""
from collections import defaultdict
from statistics import median
import json,math
tr=list(map(json.loads,open('logs/trace')))
first={r['user']:r['posterior'] for r in tr if r['hvec'] is None}
def margin(p,j):return math.log(p['S']/p[j])
for j in ['D','A']:
 base=[margin(first[r['user']],j) for r in tr]
 actual=[margin(r['posterior'],j) for r in tr]
 shift=[v-u for u,v in zip(base,actual)]
 print(j,'baseline min, median',round(min(base),3),round(median(base),3),'range of history effect',round(min(shift),3),round(max(shift),3),'minimum final margin',round(min(actual),3))
print('first state',len(first),'duplicate state counts',len(tr)-len(set(r['history'] for r in tr)))
seen=defaultdict(set)
for r in tr:seen[r['user'],r['history']].add(r['target'])
print('different targets on identical visible legacy fields',sum(len(v)>1 for v in seen.values()))
for field in ['history','full','masked_h','hvec','posterior','level']:
 buckets=defaultdict(list)
 for r in tr:
  key=(r['user'],str(r[field])) if field not in ['posterior','level'] else str(r[field])
  buckets[key].append(r['target'])
 print(field,len(buckets),'conflicting',sum(len(set(b))>1 for b in buckets.values()),'best possible lookup',sum(max(b.count(y) for y in set(b)) for b in buckets.values()))
