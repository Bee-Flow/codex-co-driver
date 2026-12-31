from pathlib import Path
import json,re,difflib,hashlib,itertools
def lines(f):return Path(f).read_text().splitlines()
def examples(part):
 out=[]
 for l in lines(part):
  k,d,t=l.split(' ',2)
  out.append([k,d,t,'',False])
 for l in lines('context.'+part):
  k,d,t=l.split(' ',2)
  prior,t=t.split('|')
  out.append([k,d,t.lstrip('!'),prior,t.startswith('!')])
 return out
def make():
 out=[]
 for j,l in enumerate(lines('families')):
  a,*other=l.split('|')
  typ=a.split()[0]
  if typ in ['ban','later','now']:a=a.split(' ',1)[1]
  else:typ='main'
  k,d,t=a.split(' ',2)
  def append(text,k,side):
   out.append(dict(id=f'f{j}{side}',family=j,kind=typ,side=side,turns=[dict(text=text,goal=None if typ=='ban' else k,level=d,write=typ not in ('later','ban') and k in ('fix','build','edit','refactor'))]))
  append(t,k,0)
  if other:
   append(other[0],k,1)
   g,s=other[1].split(' ',1);append(s,g,2)
 for j,line in enumerate(lines('sessions')):
  seq=[]
  lock=None
  for x in line.split('|'):
   flags,t=x.split(' ',1)
   if '^' in flags:lock=['astra','high']
   if '%' in flags:lock=['sol','medium']
   if '=' in flags:lock=None
   seq.append(dict(text=t,level=flags[0],write='+' in flags,manual=lock,failed='!' in flags,new='~' in flags))
  out.append(dict(id='c'+str(j),family=100+j,kind='chat',turns=seq))
 for j,t in enumerate(lines('dutch')):
  out.append(dict(id='d'+str(j),family=130+j,kind='nl',turns=[dict(text=t[2:],write=t[0]=='1')]))
 assert sum(len(x['turns'])>=20 for x in out)==5
 assert sum(x['turns'][0]['write'] for x in out if x['kind']=='main' and x['side']==0)>=20
 assert len({x['family'] for x in out})==146
 return out
def normalize(t):return ' '.join(re.findall(r'\w+',t.casefold()))
if __name__=='__main__':
 data=make()
 banks=[[normalize(x[3]+' '+x[2]) for x in examples(part)] for part in ('train','cal','val')]+[[normalize(t['text']) for x in data for t in x['turns']]]
 for a,b in itertools.combinations(banks,2):
  assert not set(a)&set(b)
  hits=[(i,j)for i,x in enumerate(a)for j,y in enumerate(b)if min(len(x),len(y))/max(len(x),len(y))>.8 and difflib.SequenceMatcher(None,x,y).ratio()>.86]
  print(len(a),len(b),'near duplicates',hits[:6])
 with open('local.jsonl','x') as out:
  for x in data:print(json.dumps(x),file=out)
