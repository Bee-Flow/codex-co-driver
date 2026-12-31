"""Local event history. Only the authenticated host is allowed to deliver events.
This module is an advisory component; it never grants permissions or runs commands.
"""
from pathlib import Path
import json,sqlite3
SOURCES={'define':'user','say':'user','cancel':'user','reopen':'user','deny':'user','permit':'user','focus':'host','unfocus':'host','observe':'host','require':'host','approve':'reviewer','pass':'runner','fail':'runner','drop':'host','invalid':'host'}
class Journal:
    def __init__(self,file=':memory:'):
        self.db=sqlite3.connect(file)
        self.db.execute('CREATE TABLE IF NOT EXISTS events(scope TEXT,n INTEGER,kind TEXT,actor TEXT,task TEXT,revision TEXT,version INTEGER,data TEXT,PRIMARY KEY(scope,n))')
    def append(self,scope,n,kind,actor,task,revision,version,value):
        if not (SOURCES.get(kind)==actor and all(type(z)==str and z for z in [scope,task,actor,revision]) and type(n)==int and type(version)==int and version>=1):raise ValueError('bad source or scope')
        with self.db:
            last=self.db.execute('SELECT max(n) FROM events WHERE scope=?',(scope,)).fetchone()[0] or 0
            if n!=last+1:raise ValueError('gap or duplicate')
            self.db.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?)',(scope,n,kind,actor,task,revision,version,json.dumps(value)))
    def replay(self,scope,current):
        tasks={};active=None
        for seq,k,key,snap,ver,raw in self.db.execute('SELECT n,kind,task,revision,version,data FROM events WHERE scope=? ORDER BY n',(scope,)):
            val=json.loads(raw)
            if k=='define':
                prior=tasks.get(key)
                if prior and ver!=prior['version']+1:raise ValueError('bad version')
                tasks[key]=dict(name=val['name'],path=val['path'],version=ver,history=[val['instruction']],closed=prior['closed'] if prior else False,restricted=prior['restricted'] if prior else False,pending=set(prior['required']) if prior else set(),required=set(prior['required']) if prior else set(),sources=[seq],observed=None)
                if key==active:active=None
                continue
            t=tasks[key]
            if t['version']!=ver:continue
            t['sources'].append(seq)
            if k=='say': t['history'].append(val)
            elif k=='focus' and snap==current and not t['closed']:active=key
            elif k=='unfocus' and active==key:active=None
            elif k=='cancel':
                t['closed']=True
                if active==key:active=None
            elif k=='deny':t['restricted']=True
            elif k=='reopen' and snap==current:
                t.update(closed=False,observed=None,pending=set(t['required']))
            elif k=='permit' and snap==current:t['restricted']=False
            elif k=='require':t['pending'].add(val);t['required'].add(val)
            elif k=='drop' and snap==current:t['required'].discard(val);t['pending'].discard(val)
            elif k=='invalid' or (k=='observe' and snap!=current):
                t['observed']=None;t['pending']=set(t['required'])
            elif k=='observe' and snap==current:
                if t['observed']!=val:t['pending']=set(t['required'])
                t['observed']=val
            elif k in ('pass','approve','fail') and snap==current and t['observed'] is not None and not t['closed'] and val in t['required']:
                if k=='fail':t['pending'].add(val)
                elif (k=='pass' and val.startswith('test:')) or (k=='approve' and val.startswith('review:')):t['pending'].discard(val)
        return tasks,active

def scope_id(project,branch,worktree):
    return json.dumps([project,branch,worktree],ensure_ascii=True,separators=(',',':'))

def turn(row,journal=None):
    """Turn verified setting records into host observations. No benchmark identifiers read."""
    own=journal is None
    j=journal if journal is not None else Journal()
    snap=row['revision']
    s=scope_id(row['project'],row['branch'],row.get('worktree',row['project']))
    seq=0
    def add(kind,value):
        nonlocal seq
        seq+=1
        j.append(s,seq,kind,SOURCES[kind],key,snap,1,value)
    for key,v in row['tasks'].items():
        if type(v['enabled'])!=bool or v['checks'] not in ('fresh','failed','absent','stale','none') or v['review'] not in ('pending','approved','none'):raise ValueError('missing or malformed facts')
        add('define',dict(name=v['name'],path=v['path'],instruction=(v['history'] or [''])[0]))
        for line in v['history'][1:]:add('say',line)
        add('observe',{'enabled':v['enabled'],'checks':v['checks'],'review':v['review']})
        if v['checks']!='none':
            add('require','test:required')
            if v['checks']=='fresh':add('pass','test:required')
            if v['checks']=='failed':add('fail','test:required')
        if v['review']!='none':
            add('require','review:required')
            if v['review']=='approved':add('approve','review:required')
        if row.get('focus')==key:add('focus','')
    state,focus=j.replay(s,snap)
    if own:j.db.close()
    return {k:dict(**v['observed'],name=v['name'],path=v['path'],history=v['history'],restricted=v['restricted'],closed=v['closed'],pending=sorted(v['pending']),sources=v['sources']) for k,v in state.items()},focus
def history(t):return ' '.join(t['history'])
def fact(t):
    m={'none':'','fresh':'The required check passed on this revision.','failed':'The required check failed.','stale':'The earlier check is out of date.','absent':'The required check has not run.'}
    r={'none':'','pending':'Required review pending.','approved':'Required review approved.'}
    return ' '.join([x for x in (t['name']+' is '+('enabled.' if t['enabled'] else 'disabled.'),m[t['checks']],r[t['review']]) if x])
def facts(row):
    recs,focus=turn(row)
    return {k:[history(v),fact(v)] for k,v in recs.items()},focus
