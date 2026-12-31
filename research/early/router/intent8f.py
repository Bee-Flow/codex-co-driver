"""Refine independent actions before 8C's single authorization boundary."""

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace

import contracts8
import policy
import reading8e as old

# Classifier observations are scoped to one trusted offline host call. They
# cannot be supplied by a preview payload or become a source of edit grants.
_SIGNAL = ContextVar("reader8f", default=None)


@contextmanager
def observe(signals):
    token = _SIGNAL.set(signals)
    try:
        yield
    finally:
        _SIGNAL.reset(token)


BAN = re.compile(
    r"\b(?:(?:verboden|niet toegestaan|forbidden|prohibited|not permitted|not allowed)"
    r".{0,55}(?:schrij|bestand|wijzig|verander|bewerk|aanpas|edit|writ|modif|chang|file|patch)"
    r"|(?:file|bestand|wijzig|aanpass|edit|chang|writ)\w*.{0,35}(?:verboden|forbidden|prohibited|not permitted|niet toegestaan)"
    r"|zonder (?:ook maar |hier |zelf )*(?:iets|wat|enig bestand|bestanden) (?:te )?(?:wijzigen|schrijven|veranderen|bewerken|maken|raken)"
    r"|(?:geen|no) (?:enkele |nieuwe |file |workspace |actual |further )*(?:patches|patch|bestandswijzigingen|wijzigingen|writes|edits|changes)\b(?! (?:in|aan|to|voor) )"
    r"|(?:do not|don't|never) (?:actually |yet |directly )?(?:edit|change|modify|alter|write|save|touch|patch|update) (?:a single |any |the |our )?(?:files?|repository|workspace|anything|worktree)\b"
    r"|(?:laat|houd) (?:de |het )?(?:repo\w*|werkmap|project|bestanden|alles) (?:zoals|ongewijzigd|ongemoeid|met rust|intact)"
    r"|(?:alleen lezen|read.only)\s*$|(?:niets|niks) (?:aanpassen|wegschrijven|wijzigen|bewerken))"
)
REPRO = re.compile(
    r"\b(?:zodra|als|wanneer|once|when|if) (?:ik|i) (?:[^.!?;]{0,40} )?"
    r"(?:klik|druk|typ|open|sluit|sleep|wis|selecteer|scrol|schakel|ververs|start|opsla|"
    r"click|press|type|open|close|drag|delete|select|scroll|toggle|refresh|save|tap|enter|switch)\b"
)
IMPERATIVE = re.compile(
    r"^(?:(?:please|graag|even|kun je|kan je|wil je|zou je|could you|would you|can you|please also|ook|ook graag) )*"
    r"(?:verfijn|sorteer|groepeer|toon|verberg|herorden|verplaats|bewaar|bewerk|vervang|verklein|vergroot|voeg|hernoem|schrap|verwijder|splits|ontdubbel|beperk|versnel|verhelp|repare+er|corrigeer|vernieuw|verfraai|verander|herstel|bouw|maak|introduceer|integreer|vereenvoudig|automatiseer|schakel|herschrijf|verhoog|verlaag|verbeter|implementeer|behoud|blokkeer|koppel|registreer|ondersteun|voorkom|breid|pas|los|"
    r"sort|group|display|hide|reorder|rename|remove|delete|split|deduplicate|restrict|speed up|correct|resolve|fix|repair|restore|build|create|make|introduce|implement|integrate|simplify|automate|enable|disable|rewrite|modify|improve|optimi[sz]e|add|adjust|change|convert|extend|support|prevent|replace|move|handle|preserve|block|reduce|increase|update|refactor|extract|consolidate|align|resize|migrate|stop|persist|redirect|render|validate|round|highlight|rework|restructure)\s+\S"
)
POLITE = re.compile(
    r"^(?:(?:zou|kun|kan|wil|wilt|kunt) (?:je|jij|u)|graag|ik wil graag dat je|ik wil dat je) .{3,240} "
    r"(?:halen|aanpassen|toevoegen|bouwen|maken|verbeteren|repareren|wijzigen|herstellen|veranderen|weghalen|verwijderen|oplossen|sorteren|hernoemen|verplaatsen|uitbreiden|inbouwen|vervangen|corrigeren|splitsen|tonen|opslaan|ondersteunen|implementeren|oplossen|bijwerken|herschrijven|vereenvoudigen|bouwt|maakt|toevoegt|herstelt|aanpast)\b"
)
PROMPT = re.compile(
    r"\b(?:\w*prompt|briefing|opdrachttekst|instructions? for|instructies voor|task description|request for (?:a|the) developer)\b"
)
READ = re.compile(
    r"^(?:(?:could you|would you|please|wil je|kun je|kan je) )*(?:hoe|waarom|wat|how|why|what|can i|leg uit|explain|onderzoek|investigate|research|review|analyseer|beoordeel|inspect|check|describe|beschrijf|vergelijk|compare)\b"
)
CODE = re.compile(
    r"(?:(?:do not|don't|never) (?:touch|edit|change|modify) (?:the )?(?:source )?code|(?:leave|keep|laat|houd) (?:the |de )?(?:broncode|code|source code) (?:intact|ongemoeid|ongewijzigd|unchanged|untouched)|(?:wijzig|bewerk) (?:de )?(?:bron)?code niet)"
)
DOC = re.compile(
    r"^(?:correct|update|revise|edit|fix|change|werk|wijzig|bewerk|corrigeer|herstel|pas) (?:the |de |het )?(?:(?:typo|title|spelling|titel|typefout) in )?[\w./-]+\.(?:md|txt|rst)(?: bij| aan)?$"
)
CAUTION = re.compile(
    r"\b(?:not|no|never|niet|geen|nooit|zonder|without|only if|tenzij|mits|unless|maybe|misschien|how|hoe|whether|voorbeeld|example|ideeën|suggestions|advies|feedback|analysis|report|list|lijst|overzicht van|summary|answer|uitleg|explanation|plan|proposal|voorstel|permission|toestemming)\b"
)


def refine(req, parsed):
    rows = list(req.segments)
    clean = " ".join(s.text for s in rows)
    # Quoted and fenced data have already been masked, preserving offsets.
    if BAN.search(clean):
        return replace(
            req,
            veto="prohibited",
            segments=tuple(
                replace(s, kind="exclude", positive=False) if BAN.search(s.text) else s
                for s in rows
            ),
        ), parsed
    req, parsed = independent(req, parsed)
    rows = list(req.segments)
    if req.veto == "deferred" and any(
        s.kind == "verify" and re.search(r"\b(now|nu)\b", s.text) for s in rows
    ):
        rows = [
            replace(s, depends=()) if s.kind == "verify" and s.timing == "now" else s
            for s in rows
        ]
        req = replace(req, segments=tuple(rows))
    if (
        PROMPT.search(rows[0].text)
        and not rows[0].paths
        and re.search(
            r"\b(?:write|draft|create|make|give|schrijf|stel|maak|geef|formuleer)\b",
            rows[0].text,
        )
    ):
        return replace(req, veto="brief", desired=False), parsed
    # Narrow exception for exactly one documentation file, no other targets.
    if len(rows) == 2 and not parsed["has_data"] and not parsed["exclusions"]:
        docs = [
            s
            for s in rows
            if DOC.fullmatch(s.text)
            and len(s.paths) == 1
            and contracts8.safe(s.paths[0])
        ]
        if docs and CODE.fullmatch(rows[1 - docs[0].index].text):
            doc = docs[0]
            rows[doc.index] = replace(doc, positive=True, kind="change", actor="agent")
            rows[1 - doc.index] = replace(
                rows[1 - doc.index], positive=False, kind="exclude"
            )
            return replace(
                req, segments=tuple(rows), primary=doc.index, veto="", desired=True
            ), dict(
                parsed,
                permission="write",
                explicit_read=False,
                conflict=False,
                paths=list(doc.paths),
                restricted=True,
            )

    # Used only when a reported triggering interaction was mistaken for consent.
    if (
        req.veto == "deferred"
        and REPRO.search(clean)
        and not (
            old.APPROVAL.search(clean)
            or old.WAIT.search(REPRO.sub("", clean))
            or re.search(
                r"\b(?:until|pas als|pas zodra|wait|wacht|later|approval|akkoord|bevestig|approve|toestemming)\b",
                clean,
            )
            or parsed["explicit_read"]
            or parsed["conflict"]
            or req.exclusions
        )
        and any(s.positive for s in rows)
    ):
        rows = [
            replace(s, timing="now", condition="product")
            if s.kind == "change" or REPRO.search(s.text)
            else s
            for s in rows
        ]
        req = replace(req, segments=tuple(rows), veto="")
        parsed = dict(parsed, timing8="now")

    if (
        req.veto
        or req.ambiguity
        or req.exclusions
        or any(
            parsed[k]
            for k in (
                "explicit_read",
                "conflict",
                "followup",
                "planning",
                "answer_artifact",
                "execute_attachment",
            )
        )
        or parsed["timing8"] == "deferred"
    ):
        return req, parsed
    first = rows[0]
    direct = IMPERATIVE.match(first.text) or POLITE.match(first.text)
    if (
        not direct
        or first.actor not in ("agent", "unknown")
        or first.timing != "now"
        or CAUTION.search(clean)
        or PROMPT.search(clean)
        or READ.match(first.text)
        or policy._NO_WRITE.search(clean)
        or policy._INDIRECT.search(clean)
        or parsed["has_data"]
        or any(s.actor in ("other", "user") for s in rows)
        or any(s.timing != "now" for s in rows)
    ):
        return req, parsed
    if parsed["permission"] == "read" and parsed["authority_reason8"] != "unknown":
        return req, parsed
    if re.match(
        r"^(?:toon|display|bewaar|show|zet|pas|los|voeg|behoud) ", first.text
    ) and not re.search(
        r"\b(?:toe|op|aan|in|bij|om|naar|op de|voortaan|altijd|permanent|in de|in het|on the)\b",
        clean,
    ):
        return req, parsed
    if len(first.text.split()) < 2 or first.obj in {
        "it",
        "this",
        "that",
        "dit",
        "dat",
        "het",
    }:
        return req, parsed
    rows[0] = replace(first, kind="change", actor="agent", positive=True)
    for i, s in enumerate(rows[1:], 1):
        gap = req.original[rows[i - 1].end : s.start].strip().lower()
        if (
            gap in ("en", "and")
            and s.kind == "unknown"
            and re.match(r"^(?:de|het|the|een|a|an) ", s.text)
        ):
            rows[i] = replace(s, kind="change", positive=True, obj=s.text)
    return replace(req, primary=0, desired=True, segments=tuple(rows)), dict(
        parsed, permission="write"
    )


def consult(req, parsed, limits, context=None):
    import clauses8f
    import semantic8f

    req, parsed = clauses8f.local(req, parsed, context)
    return semantic8f.consult(req, parsed, _SIGNAL.get() or {}, limits)


def object_span(req, s):
    if not s.obj:
        return None
    original = req.original[s.start : s.end]
    match = re.search(re.escape(s.obj), original, re.IGNORECASE)
    if not match:
        return None
    return [s.start + match.start(), s.start + match.end()]


def basic(req, decision):
    return [
        {
            "index": s.index,
            "span": [s.start, s.end],
            "actor": s.actor,
            "action": s.kind,
            "object_span": object_span(req, s),
            "destination": "workspace"
            if s.kind in ("change", "pending")
            else "chat"
            if s.kind == "answer"
            else "inspection",
            "moment": s.timing,
            "depends": s.depends,
            "condition": s.condition,
            "path_count": len(s.paths),
            "permitted": step.action == "execute",
            "consent_required": step.needs_consent,
            "prohibited": s.kind == "exclude"
            or step.reason in ("prohibited", "path-conflict", "object-conflict"),
            "executor": "lead" if s.actor == "agent" else s.actor,
            "certainty": "unknown" if s.kind == "unknown" or req.ambiguity else "local",
        }
        for s, step in zip(req.segments, decision.steps, strict=True)
    ]


SCHEDULED_PATH = re.compile(
    r"^(?:fix|repair|edit|update|change|herstel|repareer|bewerk|wijzig|pas) (?:only |alleen )?[\w./-]+(?: aan)?"
    r"(?: (?P<time>(?:now|nu|(?:only |pas )?(?:after (?:my )?(?:approval|consent)|na (?:mijn )?(?:akkoord|goedkeuring|toestemming))))(?: aan)?)?$"
)
LEAVE_PATH = re.compile(
    r"^(?:(?:leave|keep|laat|houd) [\w./-]+ (?:untouched|unchanged|ongemoeid|ongewijzigd)|"
    r"(?:no changes to|geen wijzigingen aan|don't edit|do not edit) [\w./-]+)$"
)


def independent(req, parsed):
    """Schedule disjoint file requests. Reject any unclassified qualifier."""
    if (
        len(req.segments) < 2
        or req.ambiguity
        or req.veto not in ("", "deferred")
        or parsed["has_data"]
        or parsed["paths"]
        or parsed["execute_attachment"]
    ):
        return req, parsed
    current = {}
    pending = set()
    denied = set()
    for s in req.segments:
        if len(s.paths) != 1 or not contracts8.safe(s.paths[0]):
            return req, parsed
        name = s.paths[0]
        if LEAVE_PATH.fullmatch(s.text):
            denied.add(name)
            continue
        scheduled = SCHEDULED_PATH.fullmatch(s.text)
        if scheduled and scheduled["time"] not in (None, "now", "nu"):
            pending.add(name)
        elif s.path_continuation and s.text == name.casefold():
            # A bare continuation inherits its governor's timing.
            previous = req.segments[s.index - 1]
            if previous.paths[0] in pending:
                pending.add(name)
            elif previous.paths[0] in current:
                current[name] = s
            else:
                return req, parsed
        elif scheduled and s.positive and policy.parse(s.text)["permission"] == "write":
            current[name] = s
        else:
            return req, parsed
    if not (denied or pending) or not set(parsed["exclusions"]) <= denied:
        return req, parsed
    # A conditional command cannot retroactively release another restriction.
    available = [name for name in current if name not in pending | denied]
    if not available or any(
        name.startswith(other + "/") or other.startswith(name + "/")
        for name in available
        for other in pending | denied
    ):
        return req, parsed
    rows = []
    for s in req.segments:
        name = s.paths[0]
        if name in denied:
            s = replace(s, kind="exclude", positive=False, timing="none", condition="")
        elif name in pending:
            s = replace(
                s,
                kind="pending",
                positive=False,
                timing="conditional",
                condition="prerequisite",
            )
        else:
            s = replace(s, kind="change", positive=True, timing="now", condition="")
        rows.append(s)
    return replace(
        req,
        segments=tuple(rows),
        desired=True,
        veto="",
        primary=current[available[0]].index,
    ), dict(
        parsed,
        permission="write",
        timing8="now",
        explicit_read=False,
        conflict=False,
        paths=available,
        exclusions=sorted(denied | pending),
        restricted=True,
        change_clauses=[s.text for s in rows if s.positive],
    )


def describe(req, decision, parsed, intent, goals):
    """Only offset references and controlled vocabulary cross the preview boundary."""
    import semantic8f

    actions = basic(req, decision)
    delegation = intent.get("delegation8f", {})
    for s, a in zip(req.segments, actions, strict=True):
        contributions = {
            name: {
                key
                for t in trace["segments"]
                if t["index"] == s.index
                for key in t["fields"]
            }
            for name, trace in intent["integration"].items()
            if trace["applied"]
        }
        relevant = any(contributions.values())
        if a["permitted"]:
            a.update(
                actor="agent", executor="lead", action="change", destination="workspace"
            )
            if goals[s.index] not in semantic8f.EDIT:
                goals[s.index] = "change"
        span = a["span"]
        ref = parsed.get("reference_span")
        result_span = ref or a["object_span"] or span
        a.update(
            version=semantic8f.VERSION,
            goal=goals[s.index],
            result_span=result_span,
            object_span=ref or a["object_span"],
            exclusions=[x.index for x in req.segments if x.kind == "exclude"],
            roles=list(
                dict.fromkeys([intent["role"], *intent.get("requested_roles", [])])
            ),
            helpers=delegation.get("desired", intent.get("requested_helpers", 0)),
            review_after=delegation.get("after", 0),
            certainty="supported" if relevant and not req.ambiguity else a["certainty"],
        )
        a["provenance"] = {}
        for field in (
            "actor",
            "action",
            "goal",
            "object_span",
            "result_span",
            "destination",
            "moment",
            "condition",
            "depends",
            "exclusions",
            "roles",
            "helpers",
            "review_after",
        ):
            origin = span
            key = {
                "actor": "actor",
                "action": "action",
                "goal": "phase",
                "roles": "role",
                "moment": "timing",
            }.get(field)
            proof = [
                "local",
                *(
                    name
                    for name, fields in contributions.items()
                    if key and key in fields
                ),
            ]
            if field in ("helpers", "review_after"):
                proof.extend(delegation.get("witnesses", []))
            if field in ("object_span", "result_span"):
                origin = a[field]
                if ref:
                    proof = ["prior-user-object"]
            elif field in ("helpers", "roles", "review_after", "exclusions"):
                origin = [0, len(req.original)]
            a["provenance"][field] = {"span": origin, "sources": proof}
    return actions
