"""Private 8F delegation semantics. No role, consent or execution is implied by a count."""

import hashlib
import re

import policy
import reading8e
import scope

# Preserve exact counts, including those outside the present T3 two-role limit.
_COUNTS = {
    "one": 1,
    "één": 1,
    "een": 1,
    "a": 1,
    "an": 1,
    "two": 2,
    "twee": 2,
    "three": 3,
    "drie": 3,
    "four": 4,
    "vier": 4,
    "five": 5,
    "vijf": 5,
    "six": 6,
    "zes": 6,
}
_OPEN = r"een aantal|een paar|a number of|a few|multiple|several|meert?dere|some|enkele|verschillende"
_COUNT = re.compile(
    r"\b(?:(?P<count>" + _OPEN + "|" + "|".join(_COUNTS) + r"|[1-9][0-9]{0,3}) )?"
    r"(?:(?:independent|separate|native|onafhankelijke?|extra|parallelle|parallel|different|andere|codex|read-only) ){0,5}"
    r"(?P<who>(?:sub[ -]?)?agent(?:en|s)?|helpers?|reviewers?|beoordelaars?|controleurs?|analysts?|analisten|scouts?|opinions|meningen|experts?)\b(?![-_.]\w)"
)
_CALL = re.compile(
    r"\b(?:use|bring in|involve|summon|assemble|ask|invite|consult|start|have|let|assign|engage|delegate|spawn|get|with|from|via|"
    r"laat|gebruik|stel|schakel|roep|zet|met|raadpleeg|vraag|betrek|door|inzetten|ik wil dat je|i want you to)\b"
)
_LATER = re.compile(
    r"\b(?:na (?:afloop|integratie|de (?:reparatie|wijziging|implementatie)|het (?:herstel|bewerken))|achteraf|daarna|"
    r"eindcontrole|eindreview|final review|after (?:integration|the (?:fix|change|edit)|edits|that)|afterwards|once (?:fixed|implemented|done))\b"
)
_REVIEW = re.compile(
    r"\b(?:review\w*|beoordeel\w*|beoordel\w*|controler\w*|controleer\w*|nakijken|feedback\w*|inspect\w*|opinions?|meningen|advies)\b"
)
_LINK = re.compile(
    r"https://(?:github\.com|[a-z0-9.-]+\.test)/[a-zA-Z0-9_./-]+(?=$|[\s),;])"
)
_FORWARD = re.compile(
    r"\b(?:send|give|provide|include|pass|forward|share|geef|stuur|deel|verstrek|lever)\b.{0,90}\b(?:urls?|links?|bronlinks?|sources?|bronnen|repos?)\b",
    re.IGNORECASE,
)


def _clean(text):
    return policy._QUOTED.sub(" ", policy._BLOCK.sub(" ", text))


def _sources(text):
    clean = _clean(text)
    if not _FORWARD.search(clean):
        return ()
    return tuple(dict.fromkeys(m[0].rstrip(".") for m in _LINK.finditer(clean)))


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def apply(intent, text, limits):
    """Refine the request before capacity selection, without changing write rights."""
    clean = _clean(text).casefold().replace("’", "'")
    wanted = intent["requested_helpers"] or 0
    solo = bool(intent["solo"] or scope.opt_out(clean))
    hold = None
    after = 0
    reviewer_count = 0
    now = False
    explicit = False
    for part in re.split(r"[.;!?\n]", clean):
        clause = " ".join(part.split())
        if not clause or not _COUNT.search(clause):
            continue
        if reading8e.APPROVAL.search(clause):
            hold = "Wait for approval before delegating."
            continue
        if policy._PROMPT.search(clause) or re.search(
            r"\b(?:setting|instelling|feature|functie|knop|button|interface|mode|modus) (?:with|met)\b",
            clause,
        ):
            hold = "The helper reference describes a deliverable."
            continue
        if re.search(
            r"\bniet (?:beoordeel\w*|beoordel\w*|nakijken|controleren|reviewen|inschakelen)\b",
            clause,
        ):
            hold = "The requested delegation was excluded."
            continue
        if scope._CONDITIONAL.search(clause):
            continue
        if policy._EXPLAIN.search(clause) or re.match(
            r"(?:how|hoe|why|waarom|document|describe|voorbeeld|example|i have|we have|ik heb|wij hebben)\b",
            clause,
        ):
            continue
        for match in _COUNT.finditer(clause):
            before = clause[: match.start()]
            if policy._NEG.search(before) or not _CALL.search(before):
                continue
            if re.match(
                r" (?:tests?|mode|settings|knop|uit|functie|feature|support|service|process)\b",
                clause[match.end() :],
            ):
                continue
            who = match["who"]
            count = match["count"]
            number = (
                int(count)
                if count and count.isdecimal()
                else _COUNTS.get(count, 2 if count or who.endswith(("s", "en")) else 1)
            )
            late = bool(
                _LATER.search(clause) and (_REVIEW.search(clause) or "reviewer" in who)
            )
            if late:
                after = max(after, number)
                continue
            if count is None and not _REVIEW.search(clause):
                continue
            if count is None and who.startswith("agent") and not wanted:
                continue
            if not explicit:
                wanted = 0
            explicit = True
            if who.startswith("reviewer"):
                reviewer_count = max(reviewer_count, number)
            wanted = max(wanted, number, len(intent.get("requested_roles", ())))
            now = True
        if _LATER.search(clause) and re.search(
            r"\b(?:independent|onafhankelijke|reviewer|door een ander|someone else)\b",
            clause,
        ):
            after = max(after, 1)
    if now or after:
        hold = None
    if after and not now:
        wanted = 0
    if after and not intent["read_only"]:
        intent["feedback_after"] = True
    if solo:
        intent["solo"] = True
    count = wanted + after
    if count:
        intent["agents_requested"] = True
        intent["requested_helpers"] = count
    sources = _sources(text) if count else ()
    intent["delegation8f"] = {
        "task": _digest(text),
        "hold": hold,
        "preference_solo": limits.solo,
        "desired": wanted,
        "after": after,
        "reviewers": reviewer_count,
        "explicit_count": explicit,
        "links": [_digest(link) for link in sources],
        "missing_links": bool(count and _FORWARD.search(clean) and not sources),
    }


def describe(plan, steps, available, reason):
    """The host supplies independent execution observations later."""
    req = plan.get("delegation8f", {})
    desired = req.get("desired", plan.get("requested_helpers", 0))
    later = bool(
        req.get("after") or plan["independent_review"] and not plan["read_only"]
    )
    planned = sum(s["phase"] == "start" for s in steps)
    assigned = any(s["phase"] == "after" and s["native"] == "reviewer" for s in steps)
    allowed = min(
        2 - int(later),
        plan["parallelism"] - 1,
        len(set(available) & {"analyst", "scout", "visual", "reviewer"}),
    )
    if not steps and reason:
        allowed = 0
    deviation = None
    if later and not assigned:
        deviation = (
            "Review awaits an integrated revision."
            if plan["read_only"]
            else reason
            if not steps and reason
            else "No eligible final reviewer is available."
        )
    elif desired and planned < desired:
        if not steps and reason:
            deviation = reason
        elif desired > 2 - int(later):
            deviation = (
                "T3 accepts two distinct helper roles, including any final reviewer."
            )
        elif desired > plan["parallelism"] - 1:
            deviation = "The current lane budget limits simultaneous helpers."
        else:
            deviation = "A requested independent role is unavailable."
    elif req.get("after", 0) > 1:
        deviation = "T3 can schedule only one native final reviewer."
    elif req.get("reviewers", 0) > sum(
        s["native"] == "reviewer" and s["phase"] == "start" for s in steps
    ):
        deviation = "T3 requires distinct native roles for independent opinions."
    elif req.get("missing_links"):
        deviation = "Provide public source links before handoff."
    return {
        "desired": desired,
        "allowed": allowed,
        "planned": planned,
        "started": None,
        "confirmed": None,
        "desired_after": max(req.get("after", 0), int(later)),
        "planned_after": int(assigned),
        "review_requested": later,
        "review_planned": assigned,
        "review_started": None,
        "review_confirmed": None,
        "deviation": deviation,
    }


def envelope(plan, text, scheduler, package, revision):
    """Resolve source links only for a ready, immutable read-only assignment."""
    if plan["plan_id"] != scheduler.graph["plan_id"]:
        raise ValueError("Wrong task")
    step = next(
        (
            s
            for s in plan["team"]["steps"]
            if s["native"] + (":final" if s["phase"] == "after" else "") == package
        ),
        None,
    )
    job = next((p for p in scheduler.ready() if p["id"] == package), None)
    if (
        not step
        or not job
        or job["write"]
        or job["owner"] != step["native"]
        or job["acceptance"] != step["purpose"]
        or any(job[k] != step[k] for k in ("effort", "model"))
    ):
        raise ValueError("Helper assignment unavailable")
    if step["phase"] == "after" and (
        not revision or scheduler.graph["integrated_revision"] != revision
    ):
        raise ValueError("Review requires the current integrated revision")
    req = plan["delegation8f"]
    links = _sources(text)
    if (
        req["task"] != _digest(text)
        or req["missing_links"]
        or [_digest(u) for u in links] != req["links"]
    ):
        raise ValueError("Unresolved helper sources")
    return {
        "plan_id": plan["plan_id"],
        "package": package,
        "role": job["owner"],
        "revision": revision,
        "purpose": step["purpose"],
        "sources": list(links),
        "write": False,
    }
