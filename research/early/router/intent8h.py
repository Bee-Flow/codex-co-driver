"""Resolve governing predicates after advisory reconciliation. Never add write authority."""

import re
from dataclasses import replace

import clauses8f
import engine8g
import semantic8f

MODAL = re.compile(
    r"^(?:(?:kun|kan|wil|zou|kunt) (?:je|jij|u)|(?:could|can|would) you|please|even|graag|alsjeblieft|pls|even snel|quickly|just|first|eerst) +"
)
AUTHOR = re.compile(
    r"^(?:write|create|build|add|implement|generate|schrijf|voeg|maak|bouw|genereer|implementeer) .{0,35}?(?:tests?\b|testcases?\b|testsuite\b|test suite\b)"
)
CHECK = re.compile(
    r"^(?:te+st|tset|testt|probeer .+ uit|verify|verifieer|exercise|(?:run|execute|perform|conduct|draai|voer|start|herhaal|doe|repeat|rerun) .{0,64}?(?:tests?|checks?|suite|proef|controle|benchmark|specs?)\b)|\btesten$"
)
ASSESS = re.compile(
    r"^(?:review|reviewe?n|revie+w|revieuw|critique|assess|evaluate|beoordeel|evalueer|rate|inspect .+ for flaws|(?:give|provide|geef|share) .{0,80}(?:feedback|review|opinie|oordeel|advies)|(?:check|screen|controleer|toets|loop) .{0,120}(?:for (?:bugs|issues|risks|errors|defects|mistakes|quality)|op (?:risico|fouten|gebreken|kwaliteit)|kritisch| na$)|wat vind|what do you think|noem .+ zwakke|point out|kijk .+ na)|\b(?:reviewen|beoordelen|nakijken)$"
)
INSPECT = re.compile(
    r"^(?:breng .+ in kaart|map out|find out|look into|track down|identify|determine|pinpoint|explore|examine|measure|trace|zoek .+ uit|ga .+ na|meet |inventariseer|doorgrond|verken|achterhaal|pluis|onderzoe+k|investigat\w*|diagnos\w*|reproduce|reproduceer|bekijk|analyseer|analy[sz]e)\b|\b(?:onderzoeken|achterhalen|inspecteren)$"
)
BRIEF = re.compile(
    r"^(?:draft|generate|write|give|produce|create|make|compose|prepare|schrijf|stel|maak|geef|bedenk|formuleer) .{0,70}\b(?:prompt|opdrachttekst|briefing|instructie voor|instructions for)\b"
)
CONDITION = re.compile(
    r"\b(?:if|provided|als|indien|mits|zodra|only when|pas wanneer)\b.{0,75}\b(?:reproduc\w*|replicat\w*|repro|bevestig\w*|confirm\w*|aantonen|nabootsen|verifiëren|verified|can demonstrate)\b"
)
CREATE = re.compile(
    r"^(?:implement|implementeer|develop|ontwikkel|bouw|build|create|construct|zet .+ op|set up|maak (?:een|iets)|realiseer|produce|design and build|genereer)\b|\b(?:bouwen|ontwikkelen|build|opzetten)$"
)
POST = re.compile(
    r"\b(?:(?:another|different|separate|independent|andere|onafhankelijke) (?:agent|reviewer|beoordelaar)|(?:door |een |a )reviewer|peer review|second opinion|eindreview|final review|independent\w* .{0,25}(?:check|review|assessment)|onafhankelijk\w* .{0,25}(?:controle|beoordel|nakijk|review))"
)
REVOKE = re.compile(
    r"\b(?:blijf .{0,20}af|niets (?:wijzigen|opslaan|aanpassen)|niet (?:bewerken|opslaan|wijzigen|schrijven)|raak niets aan|laat alles intact|geen schrijfrechten|hands off|no file changes|do not touch anything|leave .{0,30} untouched|read only please|permission withdrawn|stop all work)\b"
)


def read(text):
    if BRIEF.search(text):
        return "prompt"
    if AUTHOR.search(text):
        return None
    if ASSESS.search(text):
        return "review"
    if CHECK.search(text):
        return "test"
    if INSPECT.search(text):
        return "research"
    return clauses8f.read_goal(text)


def refine(req, p, goals):
    rows = list(req.segments)
    clean = " ".join(s.text for s in rows)
    veto = req.veto
    if REVOKE.search(clean) and not req.exclusions:
        veto = "prohibited"
    first = None
    waiting = False
    for i, s in enumerate(rows):
        if s.kind in ("exclude", "other"):
            continue
        text = MODAL.sub("", clauses8f.predicate(s.text))
        goal = read(text)
        if (
            i
            and not CONDITION.search(s.text)
            and p["permission"] == "write"
            and re.match(r"^(?:voer .+ door|apply .+|implement .+)$", text)
        ):
            rows[i] = replace(s, kind="change", positive=True, actor="agent")
            goals[i] = "change"
            req = replace(req, primary=i)
            continue
        if CONDITION.search(s.text) and (
            s.kind == "change" or goals[i] in semantic8f.EDIT
        ):
            rows[i] = replace(
                s,
                kind="pending",
                positive=False,
                timing="conditional",
                condition="reproduced",
                depends=(0,) if i else (),
            )
            waiting = True
            continue
        if AUTHOR.search(text) and s.kind == "change":
            goals[i] = "change"
        elif goal and not (
            i and (s.kind == "verify" or s.condition == "after-implementation")
        ):
            if i == 0:
                first = goal
            goals[i] = goal
            rows[i] = replace(
                s,
                kind="answer"
                if goal in ("review", "explain", "prompt")
                else "research",
                positive=False,
            )
        elif (
            s.kind in ("change", "pending")
            and CREATE.search(text)
            and goals[i] not in ("fix", "refactor")
        ):
            goals[i] = "build"
    req = replace(req, segments=tuple(rows), veto=veto)
    if waiting and first and req.veto == "deferred":
        req = replace(req, veto="")
    if waiting and not first:
        return replace(req, veto=veto or "deferred"), p
    # A subsequent independent edit must have its own current positive clause.
    if first and (
        waiting
        or not any(
            s.kind == "change" and (s.positive or p["permission"] == "write")
            for s in rows[1:]
        )
    ):
        p = dict(
            p, permission="read", action=first, read_goal8f=first, change_clauses=[]
        )
        req = replace(
            req,
            desired=False,
            primary=req.primary if waiting else 0,
            ambiguity=False if not veto else req.ambiguity,
        )
    return req, p


def mandatory(clean):
    return bool(
        (engine8g.review(clean) or POST.search(clean))
        and not re.search(
            r"\b(?:skip|without|geen|niet|no|do not|don't|zonder|optionally|eventueel)\b.{0,35}(?:review|controle|nakijken|agent|beoordel)",
            clean,
        )
    )
