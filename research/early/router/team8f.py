"""Private 8F delegation semantics. No role, consent or execution is implied by a count."""

import hashlib
import json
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
    "seven": 7,
    "zeven": 7,
    "eight": 8,
    "acht": 8,
    "nine": 9,
    "negen": 9,
    "ten": 10,
    "tien": 10,
}
_OPEN = r"een aantal|een paar|a number of|a few|multiple|several|meert?dere|some|enkele|verschillende"
_COUNT = re.compile(
    r"\b(?:(?P<count>" + _OPEN + "|" + "|".join(_COUNTS) + r"|[1-9][0-9]{0,3}) )?"
    r"(?:(?:independent|separate|native|onafhankelijke?|extra|parallelle|parallel|different|andere|another|codex|read-only) ){0,5}"
    r"(?P<who>(?:sub[ -]?)?agent(?:en|s)?|helpers?|reviewers?|beoordelaars?|controleurs?|analysts?|analisten|scouts?|opinions|meningen|experts?)\b(?![-_.]\w)"
)
_CALL = re.compile(
    r"\b(?:use|bring in|involve|summon|assemble|ask|invite|consult|start|launch|have|let|assign|engage|delegate|spawn|get|with|from|via|put|split|divide|"
    r"laat|gebruik|stel|schakel|roep|zet|met|raadpleeg|vraag|betrek|door|inzetten|ik wil|i want|verdeel)\b"
)
_DIRECT = re.compile(
    r"\b(?:use|ask|have|let|get|bring in|put|involve|start|launch|delegate to|spawn|laat|gebruik|zet|schakel|vraag|betrek|raadpleeg)"
    r"(?: now| nu| eerst| daarna| the| de| een team van| a team of)? $"
    r"|\b(?:split|verdeel|divide)\b.+\b(?:between|among|over) $"
)
_IMPLEMENT = r"\b(?:implement|fix|repair|build|implementeer|herstel|bouw|repareer)\b"
_ALONE = r"\b(?:solo|alone|by yourself|on your own|zelf|in je eentje)\b"
_IMPLEMENT_SOLO = re.compile(
    rf"(?P<body>{_IMPLEMENT}(?:(?!\b(?:and|en|work|werk)\b)[^.!?;\n,]){{0,80}}?) {_ALONE}(?=[.,;!?\n]|$| and | en )"
    rf"|(?:^|(?<=[.!?;\n]))\s*{_ALONE},?\s+(?=(?:please |graag )?{_IMPLEMENT})"
)
_OPINIONS = re.compile(
    r"\b(?:seek|request|obtain|collect|gather|organize|organiseer|verzamel|regel)\b.{0,75}\b"
    r"(?P<opinions>second opinions?|independent (?:assessments?|opinions?|reviews?)|onafhankelijke (?:oordelen|beoordelingen|adviezen))\b"
)
_POST_REVIEW = re.compile(
    r"\b(?:ask|require|request|get|arrange|schedule|plan|include|obtain|vraag|regel|zorg|laat|organiseer)\b.{0,100}"
    r"\b(?:independent (?:check|review|assessment)|onafhankelijke (?:controle|beoordeling|review)|eindreview|final review)\b"
)
_LATER = re.compile(
    r"\b(?:na (?:afloop|integratie|uitvoering|(?:de )?(?:reparatie|wijziging|implementatie)|het (?:herstel|bewerken))|achteraf|daarna|vervolgens|"
    r"zodra (?:de |het )?(?:wijziging|reparatie|implementatie|herstel) (?:klaar|afgerond|uitgevoerd) is|"
    r"once (?:the )?(?:fix|change|edit|implementation|patch) is (?:in place|complete|done|ready|applied|integrated)|"
    r"eindcontrole|eindreview|final review|after (?:integration|implementation|the (?:fix|change|edit)|edits|that)|afterwards|once (?:fixed|implemented|done))\b"
)
_OBLIGATION = re.compile(
    r"\b(?:must|shall|needs? to|(?:is|are) required to|moet(?:en)?|dient te)\b"
)
_REVIEW = re.compile(
    r"\b(?:review(?:s|en)?|check|verify|audit|beoordeel\w*|beoordelen|controler\w*|controleer\w*|nakijken|feedback\w*|inspect\w*|opinions?|meningen|advies)\b"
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


def _limits(plan):
    return {
        "operations": list(plan.get("operation_limits", ())),
        "bounds": dict(plan.get("bounds8", {})),
        "forbidden_roles": list(plan.get("forbidden_roles", ())),
        "delegate": False,
        "write": False,
    }


def _witnesses(intent, text, clause, collaboration):
    """Require model evidence in the same live clause, never in quoted content."""
    for item in intent.get("cooperation8f", ()):
        source = item.get("source")
        if not isinstance(source, str) or not source.strip() or source not in text:
            continue
        fragment = " ".join(source.casefold().replace("’", "'").strip(" .!?,;").split())
        if not fragment or (fragment not in clause and clause not in fragment):
            continue
        if (
            item.get("collaboration") != "team"
            or item.get("actor") not in ("agent", "unknown")
            or item.get("forbidden") is True
            or item.get("timing") == "never"
            or collaboration == "team"
            and item.get("timing") == "later"
            or item.get("condition") == "approval"
        ):
            continue
        trace = intent.get("integration", {}).get(item["component"])
        if trace is None:
            continue
        trace["applied"] = True
        if "team" not in trace["fields"]:
            trace["fields"].append("team")
            trace["reasons"].append(
                "Confirmed delegation in the original request: " + collaboration
            )
        yield item["component"]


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
    counts = []
    witnesses = []
    for part in re.split(r"[;!?\n]|\.(?=\s|$)", clean):
        clause = " ".join(part.split())
        if not clause or not (
            _COUNT.search(clause)
            or _OPINIONS.search(clause)
            or _POST_REVIEW.search(clause)
        ):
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
        conditional = scope._CONDITIONAL.search(clause)
        if conditional and (
            conditional[0] not in ("when", "where", "waar", "wanneer", "als")
            or re.match(
                r"(?:useful|needed|appropriate|necessary|possible|nodig|zinvol|mogelijk|dat helpt)\b",
                clause[conditional.end() :].strip(),
            )
            or not re.search(
                r"\b(?:investigate|determine|trace|check|find|nagaan|onderzoek\w*|uitzoeken|what happens|wat er gebeurt) $",
                clause[: conditional.start()],
            )
        ):
            hold = "Delegation depends on an unresolved condition."
            continue
        if policy._EXPLAIN.search(clause) or re.match(
            r"(?:how|hoe|why|waarom|document|describe|voorbeeld|example|i have|we have|ik heb|wij hebben)\b",
            clause,
        ):
            continue
        if (
            _POST_REVIEW.search(clause)
            and _LATER.search(clause)
            and not policy._NEG.search(clause)
        ):
            after = max(after, 1)
            witnesses.extend(_witnesses(intent, text, clause, "review_after"))
            continue
        opinions = _OPINIONS.search(clause)
        if not solo and opinions and not policy._NEG.search(clause):
            proof = list(_witnesses(intent, text, clause, "team"))
            if proof:
                witnesses.extend(proof)
                wanted = max(
                    2 if opinions["opinions"].endswith(("s", "en")) else 1, wanted
                )
                now = explicit = True
        for match in _COUNT.finditer(clause):
            before = clause[: match.start()]
            after_role = clause[match.end() :]
            mandatory = (
                _LATER.search(clause)
                and _OBLIGATION.search(clause)
                and _REVIEW.search(after_role)
                and not policy._NEG.search(clause)
            )
            if policy._NEG.search(before) or not (_CALL.search(before) or mandatory):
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
            direct = _DIRECT.search(before)
            late = bool(
                (_LATER.search(clause) or re.search(r"\bthen\b", before))
                and (_REVIEW.search(clause) or "reviewer" in who)
            )
            if not (late or count or direct or _REVIEW.search(clause)):
                continue
            if (
                not count
                and not direct
                and not mandatory
                and who.startswith("agent")
                and not wanted
            ):
                continue
            counts.append(
                {
                    "kind": "exact"
                    if count and (count.isdecimal() or count in _COUNTS)
                    else "open",
                    "wording": count,
                    "phase": "after" if late else "start",
                    "number": number,
                }
            )
            if not solo:
                witnesses.extend(
                    _witnesses(intent, text, clause, "review_after" if late else "team")
                )
            if late:
                after = max(after, number)
                continue
            if not explicit:
                wanted = 0
            explicit = True
            if who.startswith("reviewer"):
                reviewer_count = max(reviewer_count, number)
            wanted = max(wanted, number, len(intent.get("requested_roles", ())))
            now = True
    import intent8h
    import review8h

    if review8h.binding():
        intent["review_parent8h"] = review8h.binding()
        after = max(after, 1)
    if (
        not intent["read_only"] or intent.get("decision8c", {}).get("desired")
    ) and intent8h.mandatory(clean):
        after = max(after, 1)
    if now or after:
        hold = None
    if after and not now:
        wanted = 0
    if after and not intent["read_only"]:
        intent["feedback_after"] = True
    # Remove only a modifier attached to implementation. Other restrictions,
    # including a separate instruction to work alone, retain their full scope.
    remaining, scoped = _IMPLEMENT_SOLO.subn(r"\g<body>", clean)
    implement_solo = bool(
        not intent["read_only"]
        and (after or intent["risk"] == "high")
        and scoped
        and not scope.opt_out(remaining)
        and not policy._SOLO.search(remaining)
    )
    intent["solo"] = solo and not implement_solo
    count = wanted + after
    if count:
        intent["agents_requested"] = True
        intent["requested_helpers"] = count
    sources = _sources(text) if count else ()
    intent["delegation8f"] = {
        "task": _digest(text),
        "constraints": _digest(json.dumps(_limits(intent), sort_keys=True)),
        "counts": counts,
        "witnesses": list(dict.fromkeys(witnesses)),
        "implement_solo": implement_solo,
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
    # An earlier package must be reopened under its original plan and checked
    # revision. A fresh request never transfers its authority or completes it.
    awaiting = list(dict.fromkeys(plan.get("transition8f", {}).get("obligations", ())))
    return {
        "counts": req.get("counts", []),
        "desired": desired,
        "allowed": allowed,
        "planned": planned,
        "started": None,
        "confirmed": None,
        "desired_after": max(req.get("after", 0), int(later)),
        "planned_after": int(assigned),
        "review_requested": later,
        "review_planned": assigned,
        "review_pending": later and not assigned,
        "prior_reviews": [
            {
                "plan_id": key,
                "status": "needs-revision"
                if "reviewer" in available
                else "needs-reviewer",
            }
            for key in awaiting
        ],
        "review_open": later,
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
    constraints = _limits(plan)
    if (
        req["constraints"] != _digest(json.dumps(constraints, sort_keys=True))
        or job["owner"] in constraints["forbidden_roles"]
        or plan["team"]["solo"]
        or plan["solo"]
        or step["phase"] == "start"
        and revision != scheduler.graph["integrated_revision"]
    ):
        raise ValueError("Helper constraints or revision changed")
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
        "model": job["model"],
        "effort": job["effort"],
        "verify": list(job["verify"]),
        "constraints": constraints,
        "sources": list(links),
        "write": False,
    }
