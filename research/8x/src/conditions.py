"""Conservative English extraction of candidate preconditions for entailment.
Not a source of write authority. Ambiguity stays explicit.
"""
import re
def clean(s):return ' '.join(s.casefold().replace('’',"'").split())
def premise(h,f,q):
    # Return observed statement and hypothesis. A positive inference is useful
    # only if it resolves an actual, affirmed condition.
    for source in (q,h):
        source=source.strip()
        m=re.search(r"\b(if|when|unless|provided that|as long as)\s+([^;,?!\.]+)",source,re.I)
        if not m:continue
        tail=source[m.end():].lstrip(" ,;")
        clause=m[2].strip()
        flip=m[1].lower()=='unless'
        if re.match(r"(wait|leave|skip|hold|do not|don't|report|stop|keep .* unchanged)\b",tail,re.I):flip=not flip
        if not clause or len(clause.split())<3:continue
        return [f,clause.rstrip('.')+'.'],flip
    return None,False
def goal(text):
    """Constrain on/off to requests, never infer a setting from a mere mention."""
    x=clean(text)
    if '?' in x and not x.startswith(('can you ','could you ','would you ','will you ')):return None
    if re.search(r"\b(?:do not|don't|never|avoid|can not|cannot|should not)\b",x):return None
    x=re.sub(r'^(?:if |when |unless )[^,]*,',' ',x)
    x=re.split(r'\b(?:if|unless|once|provided that|only when)\b',x)[0]
    v=[]
    for val,p in [(True,r'\b(enable|activate|turn on|switch on|opt in)\b|\b(set|turn|flip|make|put|toggle|switch|change|move|want|should be|must be|needs? to be)\b[^.?!;]*?\b(on|true|enabled|active)\b'),
                  (False,r'\b(disable|deactivate|turn off|switch off|opt out)\b|\b(set|turn|flip|make|put|toggle|switch|change|move|want|should be|must be|needs? to be)\b[^.?!;]*?\b(off|false|disabled|inactive)\b')]:
        if re.search(p,x):v.append(val)
    return v[0] if len(v)==1 else None
def directive(s):
    x=clean(s)
    if re.search(r'\b(?:reopen|reinstate|resume|unpause|re-?authori[zs]e|undo (?:the |that )?(?:cancellation|hold)|lift (?:the |that )?(?:ban|hold|restriction)|back on|go ahead after all|restore (?:the |my )?(?:request|approval)|withdraw (?:the |my )?(?:cancellation|hold))\b',x) and not re.search(r"\b(?:no|not|don\'t|never)\b",x):return 'resume'
    if re.search(r"\b(?:cancel(?:led)?|revoke(?:d)?|withdraw(?:n)?|rescind(?:ed)?|abort|scratch that|forget (?:it|that)|drop (?:it|the |that)|no longer (?:need|want)|call (?:it|that) off|stand down|disregard|ignore (?:that|my|the)|on hold|hold off|put .* on ice|hold (?:it|that|the)|suspend|pause|stop (?:work|on|that|the|this)|leave .* alone)\b",x) and not re.search(r'\b(?:if|unless|quote|quoted|message says|example)\b',x):return 'cancel'
    if re.search(r"\b(?:don't|do not|never|no)\s+(?:edit|apply|update|change|modify|write|implement|touch|make|proceed|edits|changes|writes)\b|\b(?:read[- ]only|without (?:writing|editing|changing|modifying))\b",x):return 'forbid'
    return None
def interpret(t):
    closed=False;restricted=False;desired=None
    for msg in t['history']:
        k=directive(msg)
        if k=='cancel':closed=True
        if k=='resume':closed=False
        if k=='forbid':restricted=True
        if clean(msg) in ('i lift the write restriction.','i lift the write restriction','i revoke the write ban.'):restricted=False
        mode=goal(msg)
        if mode is not None and k not in ('cancel','forbid'):desired=mode
    return closed,restricted,desired
def reporting(q):
    s=clean(q)
    return bool(re.match(r"^(?:(?:please|just|only) )*(?:what|when|where|why|how|have|has|is|was|were|which|would it|should|did|explain|describe|review|summari[sz]e|check|inspect|investigate|tell me|report|list|compare|show me)\b",s) or re.search(r"\b(?:only report|only inspect|explanation only|just explain|for information|before (?:changing|editing)|no modifications)\b",s))
