import os
import sys,json,time
from pathlib import Path
sys.path[:0]=[str(Path('I1/router').resolve()),str(Path.cwd())]
import semantic8i as m
from partitions import examples
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.preprocessing import LabelEncoder
# Human-authored attribute annotations aligned to training examples, never features.
axes={
'scope':[5,8,15,17,22,25,30,35,36,41,46,49,57,64,81,82,83,84,90,91,92,96,99,104,107,110],
'interaction':[3,5,8,14,15,17,21,22,25,28,30,34,35,38,41,46,49,52,57,64,81,82,84,90,91,92,96,99,104,107,110],
'impact':[5,8,15,22,25,35,36,41,46,49,57,64,81,82,83,84,90,91,92,96,99,104,107,110],
'disruption':[15,17,22,25,30,36,46,49,57,64,82,83,84,90,99,110],
'depth':[3,6,13,14,21,23,26,28,29,32,34,38,42,45,47,50,52,55,58,62,65,70,85,86,89,93,97,98,105,108,109],
'continuity':[91,92,93,96,97,98,99,104,105,107,108,109,110]}
start=time.perf_counter()
m.init(os.environ['CODRIVER_ROUTE_MODEL'])
print('loaded',time.perf_counter()-start,m.encoder.config.architectures)
lat=[];log=[]
def vector(t):
 start=time.perf_counter();z,l=m.embed(m.clean(t));lat.append(1000*(time.perf_counter()-start));log.append(l)
 assert np.isfinite(z).all()
 return z
def prepare(part):
 data=examples(part)
 return [(t,p,f,vector(t),vector(p) if p else None)for g,l,t,p,f in data],np.array([r[:2]for r in data])
train,labels=prepare('train')
cal,c=prepare('cal')
val,v=prepare('val')
print('forwards',len(lat),'p50/p95',np.percentile(lat,[50,95]),'logit std',np.std(log,axis=0))
np.savez_compressed('logs/forwards.npz',logits=log,ms=lat)
for arm in ['lex','sem','hybrid','off']:
 x,means=m.features(train,arm)
 params={'m'+k:a for k,a in means.items()}
 u,_=m.features(cal,arm,params);w,_=m.features(val,arm,params)
 params['examples']=x
 params['bound']=np.quantile(np.max(u@x.T,axis=1),.1)
 for name,y in [('goal',labels[:,0]),('level',labels[:,1])]+[(n,['yes' if i+1 in ids else 'no' for i in range(len(train))]) for n,ids in axes.items()]:
  clf=LogisticRegression(C=8,class_weight='balanced',max_iter=600).fit(x,y)
  coef,b=clf.coef_,clf.intercept_
  if len(b)==1:coef=np.vstack([np.zeros_like(coef),coef]);b=np.r_[0,b]
  def prob(a,T):return m.softmax((a@coef.T+b)/T)
  temp=1.
  if name in ('goal','level'):
   j=int(name=='level')
   temp=min([.35,.5,.75,1,1.5,2],key=lambda t:log_loss(c[:,j],prob(u,t),labels=clf.classes_))
   p=prob(w,temp);pred=clf.classes_[p.argmax(1)]
   print(arm,name,'val',sum(pred==v[:,j]),'/',len(v),'T',temp,'NLL',round(log_loss(v[:,j],p,labels=clf.classes_),3),'confidence',round(p.max(1).mean(),3),'ood',sum((w@x.T).max(1)<params['bound']))
  params.update({name+'W':coef.astype('float32'),name+'B':b.astype('float32'),name+'L':clf.classes_,name+'T':temp})
 np.savez_compressed('I1/router/'+arm+'.npz',**params)
