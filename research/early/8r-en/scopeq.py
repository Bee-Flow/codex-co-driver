"""Read-only semantic evidence for Q. No provider, grants, case IDs or task labels."""
from functools import lru_cache
import numpy as np
from shared import init_eval as _init
from state8k import vec
from pipe8 import digest

# Contrasting full descriptions in the frozen encoder. Never match words or regexes.
JOINT=(
  "Competing requirements have to hold simultaneously when several interacting parts change.",
  "An operation in one service interferes with another, so the two have to be reconciled.",
  "Maintain consistent state across components under concurrent updates and partial failure.",
  "Satisfy a shared constraint while independent processes compete for the same resource.",
  "The outcome depends on the combined behaviour of multiple systems under changing conditions.",
)
LOCAL=(
  "The issue is isolated to displaying an incorrect value in a single place.",
  "One small local correction is enough, with no change to other components.",
  "Inspect an individual example and correct the expected value of a calculation.",
  "A minor formatting or spelling problem can be reproduced in one field.",
  "The existing behavior stays the same, just check the reported defect.",
)
FOLLOW=("Go on.", "Make the fix.", "Please do that.", "Solve it.", "Yes, proceed.", "Handle the problem.", "Correct the issue.", "Do the necessary work.", "Get this working.")
REPORT=("Explain the result.", "What happened?", "Show a summary.", "Only report the problem.", "Do not fix it.", "Wait for my approval.", "Cancel that.")
@lru_cache(maxsize=1)
def anchors():
    a,b=(np.stack([vec(t) for t in group]).mean(0) for group in (JOINT,LOCAL))
    u=a-b
    return (a+b)/2,u/np.linalg.norm(u),np.stack([vec(t) for t in FOLLOW]),np.stack([vec(t) for t in REPORT])

def features(text):
    center,axis,continuation,report=anchors()
    z=vec(text)
    scope=float((z-center)@axis)
    y,n=float((continuation@z).max()),float((report@z).max())
    return scope,y,n

def interpret(text):
    v,yes,no=features(text)
    if no>=.76 and no>=yes-.02:
        return "report"
    if yes>=.75 and yes>no+.02:
        return "continue"
    return "scope"

def remember(prior,text):
    try:
        if not text.strip() or len(text)>4096:
            return ()
        kind=interpret(text)
        if kind=="report":
            return ()
        if kind=="continue":
            return prior
        return (*prior,text)[-2:]
    except Exception:
        return ()

def evidence(x,prior):
    s=x.state
    if (x.shadow or s.environment or s.advanced or s.recovered or s.conflict or
            not s.failures or s.bound or s.active or not prior or len(x.text)>4096):
        return None
    attempts={(suite,cause) for suite,cause,attempt,repair,rev in s.attempts
              if all((suite,cause,attempt,rev)) and rev==s.revision
              and (suite+'|'+cause) in dict(s.failures) and suite in s.open_work
              and any(key==suite and code!=0 and r==rev for key,code,r in s.tests)}
    if not attempts:
        return None
    kind=interpret(x.text)
    if kind=='report':
        return None
    if kind=='continue':
        if len(prior)<2:
            return None
        before,current=prior
    else:
        before,current=prior[-1],x.text
    if before==current or not before.strip() or not current.strip():
        return None
    base=features(before)[0]
    now=features(current)[0]
    rise=now-base
    # A dependency may lower the change threshold, never trigger the switch alone.
    limit=.04 if s.dependencies else .08
    if not (now>=-.05 and rise>=limit):
        return None
    return dict(source=kind,old=digest(before),new=digest(current),question=digest(x.text),
                prior_score=round(base,6),joint_score=round(now,6),gain=round(rise,6),
                required_gain=limit,dependency=bool(s.dependencies),verified_open=len(attempts))
