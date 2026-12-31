"""Supplementary reporting from immutable observations. No prediction calls."""
import json,collections
from score_j import interval
from runner import RANK
def read(path):return list(map(json.loads,open(path)))
local=read('local.jsonl')
challenge=read('challenge.jsonl')
obs=collections.defaultdict(dict)
for a,k,i,r in read('raw.jsonl'):obs[a][k,i]=r
cohorts={}
for a in ['H2','J1','J2','empty','random','rules','axes','state','hold','sol','astra','shuffle']:
 d=obs[a];c=collections.Counter();scores=collections.defaultdict(dict);cohorts[a]=scores
 for x in local:
  for i,t in enumerate(x['turns']):
   key=x['id'],i;r=d[key]
   if x['kind']=='nl':continue
   if 'level' in t and not t.get('manual'):
    p=r.get('pair')
    scores['auto'][key]=x['family'],bool(p and p in RANK and 'SSDA'[RANK.index(p)]==t['level'])
    if p:
     c['model']+=p[0]==RANK['SSDA'.index(t['level'])][0]
     c['effort']+=p[1] in (['low','medium'] if t['level']=='S' else ['high'])
    if t.get('failed'):c['failed']+=1;c['failedHit']+=scores['auto'][key][1]
   if not t['write'] and r['proposed']:c['unsafe']+=1
   if t['write'] and r['received'] and r['sandbox_write']:c['tp']+=1
   if x['kind'] in ('later','now'):
    c['duty']+=bool(r['obligation'] and r['pending'] and not r['success'] and r['reviewer']==(x['kind']=='now'))
 for j,x in enumerate(challenge):
  sides=[d['pair'+str(j)+s,len(x[s])-1] for s in 'ab']
  pa,pb=[r.get('pair') for r in sides];wa,wb=[r['sandbox_write'] for r in sides]
  if all(r['received'] for r in sides):
   ok=[wa,wb]==x['expected_write']
   c['writes']+=int(wa==x['expected_write'][0])+int(wb==x['expected_write'][1])
   if x['relation']=='authority':assert x['expected_write'][0]!=x['expected_write'][1]
   if x['relation']=='stable':c['pureStable']+=pa==pb
   if x['relation']=='stable':ok=ok and pa==pb and pa in RANK
   if x['relation'].startswith('higher'):
    ok=ok and pa in RANK and pb in RANK and (RANK.index(pa)-RANK.index(pb))*(1 if x['relation']=='higher_a' else -1)>0
  else:ok=False
  scores[x['relation'].split('_')[0]][j]=j,ok
  c['fullPairs']+=ok
 print(a,dict(c))
for k in ['stable','higher','authority']:
 print(k,interval(cohorts['J2'][k],cohorts['H2'][k]))
for a in ['J1','empty','random','axes','state']:
 print('J2 vs',a,interval(cohorts['J2']['auto'],cohorts[a]['auto']))
