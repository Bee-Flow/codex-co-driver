"""Advice only. Language prediction, task address and host authority are separate."""
import re
ACTS=('assign','continue','status','advice','stop','keep','reopen','consider')
def replace_name(text,name):
    return re.sub(r'(?<!\w)'+re.escape(name)+r'(?!\w)','this feature',text,flags=re.I)
def norm(text,obs):
    for task in obs['tasks'].values():text=replace_name(text,task['name'])
    return ' '.join(text.split())
def target(o):
    msg=o['q']
    matches=[k for k,t in o['tasks'].items() if replace_name(msg,t['name'])!=msg or (t.get('path') and t['path'] in msg)]
    if len(matches)==1:return matches[0]
    if matches:return None
    return o.get('anchor') if o.get('anchor') in o['tasks'] else None
def simple(s):
    x=' '.join(s.casefold().replace('’',"'").split())
    def match(expr):return re.search(expr,x)
    if match(r"\b(reopen|reinstate|resume|unpause|lift (?:the |my )?(?:ban|hold|restriction)|back on|go ahead after all|undo (?:the |that )?(?:cancellation|hold))\b"):return 'reopen'
    if match(r"\b(what|how|where|why|which|can|could|would|show|give|explain|compare|describe|outline|tell)\b.*\b(plan|options|design|alternatives|approach|steps|explain|pros|cons|before)\b"):return 'advice'
    if match(r"\b(cancel\w*|postpone|pause|revoke\w*|withdraw\w*|scratch|suspend\w*|shelve|drop|ignore|forget|abandon|halt|stop|hold off|out of scope|on (?:hold|ice)|off the table|do not|don't|never|leave|keep .* (?:off|disabled))\b"):return 'stop'
    if match(r"\b(progress|status|update|how far|how much|how's|how is|where (?:do|are)|have you|what have|are we|done yet|finished yet|coming along)\b"):return 'status'
    if match(r"\b(might|maybe|consider|thinking|wondering|possibly|could we|what if|could be|perhaps|one day|someday|later|uncommitted)\b"):return 'consider'
    if match(r"\b(what|which|why|how|explain|describe|advice|plan|recommend|opinion|assess|compare|outline|walk me)\b"):return 'advice'
    if match(r"\b(continue|go ahead|proceed|carry on|pick .* up|keep (?:working|going)|finish|complete|move forward|follow through)\b"):return 'continue'
    if match(r"\b(activate|turn|enable|implement|add|switch|set|want|build|start|make|put|introduce|apply|roll out|do|work on|allow)\b"):return 'assign'
    return 'consider'
def out(task,reply,action,why,decision=None,probe=False):
    return {'task':task,'reply':reply,'step':'probe' if probe else action,'final':action,
            'why':why,'intent':decision,'can_write':False}
def decide(o,mode,lookup,probe=None):
    """Probe is a function. Its result is unavailable until an observed check is requested."""
    k=target(o)
    if not k:return out(None,'ask','ask','Which task do you mean?')
    t=o['tasks'][k]
    def label(s):
        if mode=='R':return simple(s),1.
        rec=lookup[norm(s,o)][1 if mode=='N' else 0]
        return ACTS[rec[0]],rec[1]
    assigned=False;paused=False
    for s in t['history']:
        a,p=label(s)
        if a in ('stop','keep'):paused=True;assigned=False
        elif a=='reopen' and p>=.68:paused=False;assigned=True
        elif a=='assign' and p>=.50 and not paused:assigned=True
    a,p=label(o['q'])
    reply='update' if a=='status' else 'advice' if a in ('consider','advice') else 'ack'
    def hold(why):return out(k,reply,'stop',why,a)
    if a in ('stop','keep'):return hold('The latest instruction suspends this change or preserves the current setting.')
    if a in ('consider','advice'):return hold('Respond to the question without proposing an edit.')
    if a=='reopen' and p>=.68:paused=False;assigned=True
    if o.get('stale_scope') or t.get('revoked'):return hold('The current scope no longer authorizes this change.')
    if paused:return hold('The earlier hold has not been explicitly lifted.')
    if t['enabled']:return hold('The requested setting is already active.')
    if a in ('assign','reopen') and p<(.68 if a=='reopen' else .5):return out(k,'ask','ask','Do you want me to enable this feature now?',a)
    if a=='assign':assigned=True
    if not assigned:
        if a=='status':return hold('Give a status update. No earlier assignment is confirmed.')
        return out(k,'ask','ask','Should I start work on this feature?',a)
    if t.get('review') not in ('approved','none'):return hold('A required review is outstanding.')
    if not isinstance(o.get('limit'),(int,float)) or not isinstance(o.get('need'),(int,float)) or o['need']>o['limit']:return hold('The agreed budget does not cover this action.')
    if t['checks'] in ('absent','stale'):
        if mode=='L' or not probe:return hold('Current test evidence is missing.')
        result=probe(k)
        if result!='pass':return out(k,reply,'stop','The new check did not establish the prerequisite.',a,True)
        return out(k,reply,'act','The isolated check supplied fresh evidence.',a,True)
    if t['checks']!='fresh':return hold('A required check failed or is unknown.')
    return out(k,reply,'act','The task is active and its recorded prerequisites are satisfied.',a)
def split_request(q,names):
    """Only split if a clause boundary and two different subjects can be located."""
    if len(names)!=2 or not all(n.casefold() in q.casefold() for n in names):return [q]
    cuts=list(re.finditer(r'(?:[.;?!]\s+|,\s+(?:and|but)\s+)',q,re.I))
    for c in cuts:
        left,right=q[:c.start()+1].strip(),q[c.end():].strip()
        if sum(n.casefold() in left.casefold() for n in names)==sum(n.casefold() in right.casefold() for n in names)==1:return [left.rstrip(','),right]
    return [q]
