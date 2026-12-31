"""Restrict a trained decision to the pre-existing verified, authorized proposal."""
import json,os,math
from pathlib import Path
from functools import lru_cache
import numpy as np
from pipe8 import digest
from scopeq import features
from state8k import vec
from common import en

def valid(x,recent):
 s=x.state
 if (x.shadow or s.environment or s.advanced or s.recovered or s.conflict or not s.failures
   or s.bound or s.active or len(recent)!=2 or not s.last or s.last!=recent[-1]
   or recent[0]==recent[1] or any(not t.strip() or len(t)>4096 for t in (*recent,x.text))):
  return False
 return any(all((suite,cause,attempt,rev)) and rev==s.revision
            and (suite+'|'+cause) in dict(s.failures) and suite in s.open_work
            and any(key==suite and code!=0 and r==rev for key,code,r in s.tests)
            for suite,cause,attempt,repair,rev in s.attempts)

@lru_cache(maxsize=2)
def loadnet(arm):
 from model8r import Adapt,load_file,paramsum,short
 name='bge817' if arm=='R' else 'linear'
 p=load_file('models/'+name+'.safetensors')
 m=Adapt('bge','bge','cpu')
 if arm=='R':
    meta=json.load(open('models/bge817.metrics.json'))
    assert paramsum(p)==''.join(meta['tensor_digest'])
    assert short('bge/model.safetensors')==''.join(meta['weight_sha'])
    m.low.data.copy_(p['low']);m.high.data.copy_(p['high']);m.active=True
 return m,p['W'],p['B']
@lru_cache(maxsize=1024)
def compute(arm,g,change,question):
 import torch
 m,w,b=loadnet(arm)
 with torch.inference_mode():
  z=m.encode([g,change,question])
  sc=(z[1]-.25*z[0])@w[0]+b[0]; intent=z[2]@w[1]+b[1]
  assert torch.isfinite(sc) and torch.isfinite(intent)
  return float(sc),float(intent)
def note(x,rec,arm,result):
 if not valid(x,rec):return None
 g,current=rec
 if arm=='Rule':
  _,f,h=features(x.text)
  intent=f-h
  sc=features(current)[0]+.05
  trigger=intent>.02 and sc>=0
 else:
  sc,intent=compute(arm,g,current,x.text)
  trigger=sc>=0 and intent>=0
 result['r_scores']=[sc,intent]
 if not trigger:return None
 return dict(source=arm,old=digest(g),new=digest(current),question=digest(x.text),verified_open=1)
