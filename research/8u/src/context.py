"""Offline context experiments. A classifier does not grant filesystem access."""
from dataclasses import dataclass
import random
import torch
import numpy as np
import intent_model as im

NO_HISTORY = 'No previous instruction.'
NO_FACT = 'No update.'


@dataclass(frozen=True)
class Event:
    project: str
    task: str
    prior: str
    observation: str


def select(events, project, task, current):
    """Use only matches to a trusted (project, task) handle. No fuzzy inference."""
    if not (project and task and current.strip()):
        raise ValueError('missing task binding or latest instruction')
    kept = [e for e in events if (e.project, e.task) == (project, task)]
    if not kept or not any(e.prior.strip() for e in kept) or not any(e.observation.strip() for e in kept):
        raise ValueError('context missing for that task')
    return (' '.join(e.prior for e in kept if e.prior.strip()),
            ' '.join(e.observation for e in kept if e.observation.strip()), current)


def flatten(events, project, task, current):
    def join(field):
        return ' '.join(f'{r.project} {r.task}: {getattr(r,field)}' for r in events)
    return join('prior'), join('observation'), f'{project} {task}: {current}'


def tokenize(tok, triple, cap=192, recent=False):
    """Research only. Never truncate a user turn. The recent-window comparator drops old context."""
    if cap not in (192, 512):
        raise ValueError('invalid length')
    h,e,c=triple
    if not all(s.strip() for s in triple):
        raise ValueError('blank field')
    ids=tok.encode('Previous user: '+h+'\nObserved: '+e,'User now: '+c).ids
    if ids.count(102)!=2 or ids.count(101)!=1 or 0 in ids:
        raise ValueError('reserved token')
    if len(ids)>cap:
        if not recent or len(ids)-ids.index(102) >= cap:
            raise ValueError('input exceeds selected context')
        ids=[101]+ids[-(cap-1):]
    return ids


@torch.inference_mode()
def scores(w, p, rows, batch=16):
    # The original training functions enforce 192. This separate inference path
    # directly checks the loaded base's positional embeddings to probe 512.
    npos = w['embeddings.position_embeddings.weight'].shape[0]
    assert npos==512
    assert all(1<len(r)<=npos and r.count(102)==2 for r in rows)
    out=[]
    for i in range(0,len(rows),batch):
        rs=rows[i:i+batch]
        n=max(map(len,rs))
        ids=torch.tensor([r+[0]*(n-len(r)) for r in rs],device='cpu')
        sep=ids.eq(102).long()
        tt=(sep.cumsum(1)-sep)*ids.ne(0)
        out.append(im.forward(w,p,ids,tt)[:,0].numpy())
    a=np.concatenate(out)
    assert np.isfinite(a).all()
    return a
