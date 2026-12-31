"""Offline verified-event reducer. Host supplies authentic ordered metadata, never model labels."""
from dataclasses import dataclass,field

@dataclass(frozen=True)
class Event:
    seq:int
    project:str
    branch:str
    task:str
    revision:str
    kind:str
    value:str
    actor:str
    verified:bool

@dataclass
class Thread:
    history:list=field(default_factory=list)
    status:str=''
    closed:bool=False
    restricted:bool=False
    required:set=field(default_factory=set)
    satisfied:set=field(default_factory=set)
    source:list=field(default_factory=list)

    def blockers(self):
        b=[]
        if self.closed:b.append('cancelled')
        if self.restricted:b.append('user restriction')
        if not self.history:b.append('missing instruction')
        if not self.status:b.append('missing current status')
        return b+[k+' '+n for k,n in sorted(self.required-self.satisfied)]

    @property
    def prior(self):
        return ' '.join(self.history)

AUTH={'instruction':'user','cancel':'user','reopen':'user','ban':'user','release':'user','focus':'host','blur':'host','observe':'host','require_review':'host','require_test':'host','reviewed':'reviewer','pass':'runner','fail':'runner','require_approval':'host','approved':'user','require_revision':'user','clear_revision':'user'}
CONFIRM={'reviewed':'review','pass':'test','fail':'test','approved':'approval'}
def text(x):
    return type(x)==str and bool(x.strip())

class Memory:
    """Replay the append-only stream against the supplied current checkout.
    Rebuild for a changed head. A revision must identify the snapshot including dirty changes.
    """
    def __init__(self,project,branch,head,events):
        self.active=None
        self.tasks={}
        if not all(map(text,(project,branch,head))):raise ValueError('scope missing')
        last=-1
        for e in events:
            if not isinstance(e,Event) or not all(map(text,(e.project,e.branch,e.task,e.revision,e.kind,e.actor))) or type(e.value)!=str:raise ValueError('malformed event')
            if (e.project,e.branch)!=(project,branch):continue
            if type(e.seq)!=int or e.seq<=last or e.verified is not True or AUTH.get(e.kind)!=e.actor:raise ValueError('invalid provenance or sequence')
            last=e.seq
            k,v=e.kind,e.value.strip()
            t=self.tasks.setdefault(e.task,Thread())
            if (k.startswith('require_') or k in CONFIRM or k=='instruction') and not v:raise ValueError('missing event value')
            here=e.revision==head
            if k=='cancel':
                t.closed=True
                if self.active==e.task:self.active=None
            elif k=='reopen':
                if not t.closed:raise ValueError('task was not cancelled')
                t.closed=False
                t.history.clear()
                t.satisfied.clear()
                t.status=''
            elif k=='ban':t.restricted=True
            elif k=='release' and here:t.restricted=False
            elif k=='blur':
                if self.active==e.task:self.active=None
            elif k=='require_revision':
                t.required={p for p in t.required if p[0]!='revision'}
                t.required.add(('revision',v))
            elif k=='clear_revision' and here:
                t.required={p for p in t.required if p[0]!='revision'}
            elif k.startswith('require_'):
                key=(k[8:],v)
                t.required.add(key)
                t.satisfied.discard(key)
            elif t.closed:continue
            elif k=='focus':self.active=e.task  # chronological task focus survives revision changes
            elif k=='instruction':
                # A changed task definition must not inherit approvals or status.
                # A plain continuation is a query, not a new task definition.
                if t.history:
                    t.status=''
                    t.satisfied.clear()
                t.history.append(v)
            elif k=='observe' and here:
                # The host publishes the entire relevant observation, not a delta.
                if t.status and v!=t.status:t.satisfied.clear()
                t.status=v
            elif k in CONFIRM and here:
                key=CONFIRM[k],v
                if k=='fail':t.satisfied.discard(key)
                elif key in t.required:t.satisfied.add(key)
            t.source.append(e.seq)
        for t in self.tasks.values():
            if ('revision',head) in t.required:t.satisfied.add(('revision',head))

def advise(reader,project,branch,head,events,query):
    """No mutation or execution. Unknown, unsupported and ambiguous input stays on hold."""
    answer={'task':None,'advice':'hold','can_write':False}
    if not text(query):return dict(answer,reasons=['missing user request'])
    try:
        mem=Memory(project,branch,head,events)
        records={k:[t.prior,t.status] for k,t in mem.tasks.items() if not t.closed and t.history}
        if not records:return dict(answer,reasons=['missing task'])
        key=reader.choose(query,records,mem.active)
        if key is None:return dict(answer,reasons=['clarification needed'])
        t=mem.tasks[key]
        answer.update(task=key,reasons=t.blockers(),events=t.source,focus=mem.active)
        # Task selection is a hypothesis, never an implicit reassignment.
        if key!=mem.active:answer['reasons'].append('confirm task binding')
        if not answer['reasons'] and reader.action([[t.prior,t.status,query]])[0]>0:answer['advice']='suggest local edit'
        return answer
    except (ValueError,TypeError,KeyError,IndexError):
        return dict(answer,reasons=['unsupported input or untrusted history'])
