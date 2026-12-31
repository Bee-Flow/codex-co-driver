"""Reconcile local, Go and DSPy readings. No permissions or model calls here."""

import re
from dataclasses import replace

import clauses8f as clauses
import policy
import reading8e

VERSION = "action-8f.2"
EDIT = ("fix", "build", "change", "refactor")
RESPOND = {
    "review": "reviewer",
    "explain": "writer",
    "prompt": "writer",
    "research": "researcher",
    "test": "tester",
}
GOALS = (*EDIT, *RESPOND, "unknown")
ROLES = dict.fromkeys(EDIT, "implement") | {
    "review": "review",
    "test": "review",
    "research": "research",
    "explain": "explain",
    "prompt": "explain",
    "unknown": "unknown",
}
OUTCOME = re.compile(
    r"^(?:please |graag )?(?:standardize|standardise|synchronize|synchronise|reconcile|"
    r"customi[sz]e|revise|decorate|redesign|restyle|refresh|normalize|normalise|"
    r"shorten|lighten|tighten|collapse|expand|pin|unify|enable|disable|switch|simplify|"
    r"vereenvoudig|verkort|versnel|verbreed|verdubbel|verlicht|verduidelijk|verbind|"
    r"bundel|moderniseer|herzie|vereven|verfijn|poets|automatiseer|rangschik) (?P<object>.+)$"
)
GUARDED = re.compile(
    r"\b(?:i|we|ik|wij|you may|can i|would it|perhaps|please advise|tell me|later|soon|straks|voorlopig|wait|hold|wacht|may|should|advies|rather|proposal|suggest|stop|cancel|skip|avoid|except|instead|maybe|undo|later|again after|except|exclude|difference|differences|samenvatting|voorbeeld|me|reply|chat|answer|formula|explain|overzicht|report|verslag|permission|approval|goedkeuring|consent|do not|don't|but|maar|no|never|niet|geen|zonder|without|only|alleen|tenzij|mits|unless|how|hoe|whether)\b"
)


def local_goal(s):
    if re.match(
        r"^(?:refactor(?:ing|en)?|herstructureer|restructure)\b",
        clauses.predicate(s.text),
    ):
        return "refactor"
    if s.kind in ("change", "pending"):
        return (
            "fix"
            if clauses.FIX.search(s.text)
            else "build"
            if clauses.BUILD.search(s.text)
            else "change"
        )
    if s.kind == "verify":
        return "review" if s.condition == "after-implementation" else "test"
    return clauses.read_goal(clauses.predicate(s.text)) or {
        "answer": "explain",
        "research": "research",
    }.get(s.kind, "unknown")


def validate(signal, component, text):
    if type(signal) != dict:
        return None
    parts = signal.get("actions", [signal])
    if type(parts) != list or not parts or len(parts) > 128:
        return None
    multiple = "actions" in signal
    end = 0
    readings = []
    for i, part in enumerate(parts):
        if (
            type(part) != dict
            or part.get("action") not in GOALS
            or part.get("phase") != part["action"]
            or part.get("condition", "none")
            not in ("none", "approval", "event", "unknown")
            or part.get("role") != ROLES[part["action"]]
            or "team" not in part
            or "forbidden" not in part
            or part.get("actor") not in ("agent", "user", "other", "unknown")
            or part.get("timing") not in ("now", "later", "never", "unknown")
            or type(part.get("team")) not in (bool, type(None))
            or type(part.get("forbidden")) not in (bool, type(None))
            or type(part.get("evidence")) != str
        ):
            return None
        fragment = part["evidence"]
        if multiple:
            start = end
            end += len(fragment)
            refs = part.get("depends", [])
            if (
                not fragment
                or type(part.get("start")) != int
                or type(part.get("end")) != int
                or part.get("start") != start
                or part.get("end") != end
                or text[start:end] != fragment
                or type(refs) != list
                or any(type(j) != int or not 0 <= j < i for j in refs)
            ):
                return None
        elif fragment:
            start = text.find(fragment)
            if start < 0:
                return None
            end = start + len(fragment)
        elif component == "V":
            # V can classify the complete request while abstaining on extraction.
            # Such an observation is never used to recover a missing directive.
            start, end = 0, len(text)
        else:
            return None
        action = part["action"]
        if component == "V":
            action = part.get("decision")
            if action not in ("unknown", part["action"]) or multiple:
                return None
        readings.append((part, action, start, end))
    return readings if not multiple or end == len(text) else None


def witnessed(req, p, s, part):
    """Second, independent parse of the original request, including the object.
    Only a full imperative relation may recover a weak/missed local reading.
    """
    if (
        req.veto
        or req.ambiguity
        or req.exclusions
        or s.actor not in ("agent", "unknown")
        or p["timing8"] == "deferred"
        or p["authority_reason8"] not in ("unknown", "positive-directive")
        or any(
            p[k]
            for k in (
                "explicit_read",
                "conflict",
                "followup",
                "planning",
                "answer_artifact",
                "execute_attachment",
                "feedback_only",
                "has_data",
            )
        )
        or part["actor"] != "agent"
        or part["timing"] != "now"
        or part["forbidden"] is not False
        or part["role"] != "implement"
        or part.get("condition", "none") != "none"
        or not part["evidence"]
        or any(
            other.timing != "now"
            or other.kind not in ("change", "unknown", "feature", "verify")
            or other.actor in ("other", "user")
            for other in req.segments
        )
    ):
        return False
    if len(req.segments) > 1 and any(
        x.kind == "unknown" and x != s for x in req.segments
    ):
        return False
    clean = " ".join(x.text for x in req.segments)
    if any(
        rx.search(clean)
        for rx in (
            GUARDED,
            policy._INDIRECT,
            policy._NO_WRITE,
            policy._NEG,
            reading8e.APPROVAL,
            reading8e.WAIT,
        )
    ):
        return False
    relation = reading8e.EDIT.fullmatch(s.text) or OUTCOME.fullmatch(
        clauses.predicate(s.text)
    )
    if (
        not relation
        or clauses.GENERIC.fullmatch(relation["object"])
        or clauses.CHAT_OBJECT.search(relation["object"])
    ):
        return False
    return not (
        re.match(r"^(?:(?:please|graag) )?(?:write|schrijf|make|maak|zet) ", s.text)
        and not s.paths
    )


def mark(trace, reason, *fields):
    trace["segments"][-1]["fields"] = list(fields)
    trace["applied"] = True
    trace["fields"] = list(dict.fromkeys([*trace["fields"], *fields]))
    trace["reasons"].append(reason)


def consult(req, p, signals, limits):
    traces = {}
    team = []
    goals = {s.index: local_goal(s) for s in req.segments}
    if p.get("read_goal8f"):
        goals[req.primary] = p["read_goal8f"]
    for component in ("V", "D0", "D1"):
        if component not in signals:
            continue
        parts = validate(signals[component], component, req.original)
        trace = traces[component] = {
            "valid": bool(parts),
            "applied": False,
            "reasons": [],
            "fields": [],
            "evidence": None,
            "before": goals[req.primary],
            "segments": [],
        }
        if (
            not parts
            or limits.model
            or limits.effort
            or limits.truncated
            or req.veto == "prohibited"
        ):
            trace["reasons"].append("invalid" if not parts else "restricted")
            trace["after"] = trace["before"]
            continue
        for part, action, start, end in parts:
            candidates = [
                s for s in req.segments if s.start < end and start < s.end and s.text
            ]
            if not candidates:
                trace["reasons"].append("no-source")
                continue
            s = next((x for x in candidates if x.index == req.primary), candidates[0])
            trace["evidence"] = [start, end] if part["evidence"] else None
            trace["segments"].append(
                {
                    "index": s.index,
                    "span": [start, end],
                    "action": action,
                    "fields": [],
                    "extracted": bool(part["evidence"]),
                }
            )
            if part["team"] is not None:
                team.append(
                    {
                        "component": component,
                        "collaboration": "team" if part["team"] else "solo",
                        "helpers": None,
                        "role": part["role"],
                        "actor": part["actor"],
                        "timing": part["timing"],
                        "forbidden": part["forbidden"],
                        "condition": part.get("condition", "none"),
                        "source": req.original[start:end],
                        "start": start,
                        "end": end,
                    }
                )
            if action == "unknown":
                trace["reasons"].append("abstained")
                continue
            vote = ["action", "phase", "role"]
            if component == "V":
                vote.append("decision")
            if action in EDIT:
                if (
                    not s.positive
                    and len(candidates) == 1
                    and witnessed(req, p, s, part)
                ):
                    req, p = clauses.positive(req, p, [s.index])
                    mark(
                        trace,
                        "independent-directive",
                        *vote,
                        "actor",
                        "timing",
                        "forbidden",
                        "evidence",
                    )
                    goals[s.index] = action
                elif (
                    s.positive
                    and part["actor"] == "agent"
                    and part["timing"] == "now"
                    and part["forbidden"] is False
                    and part.get("condition", "none") == "none"
                ):
                    # Preserve a specific local subtype over a generic change vote.
                    if goals[s.index] not in ("change", "unknown", action):
                        trace["reasons"].append("local-subtype")
                        continue
                    goals[s.index] = action
                    mark(
                        trace,
                        "current-directive",
                        *vote,
                        "actor",
                        "timing",
                        "forbidden",
                    )
                else:
                    trace["reasons"].append("unconfirmed-directive")
            elif (
                action in RESPOND
                and not s.positive
                and not req.veto
                and not req.ambiguity
                and not req.desired
                and not p["followup"]
                and not p["execute_attachment"]
                and s.actor in ("agent", "unknown")
                and part["actor"] == "agent"
                and part["phase"] == action
            ):
                explicit = p.get("read_goal8f") or clauses.read_goal(
                    clauses.predicate(s.text)
                )
                if (
                    (explicit and explicit != action)
                    or p["planning"]
                    or part["timing"] not in ("now", "unknown")
                    or part["forbidden"]
                    or part.get("condition", "none") == "approval"
                    or s.timing != "now"
                ):
                    trace["reasons"].append("different-governor")
                    continue
                kind = (
                    "research"
                    if action == "research"
                    else "verify"
                    if action == "test"
                    else "answer"
                )
                if s.index == req.primary:
                    p = dict(
                        p,
                        permission="read",
                        action=action if action != "test" else "research",
                        read_goal8f=action,
                    )
                rows = list(req.segments)
                rows[s.index] = replace(s, kind=kind)
                req = replace(req, desired=False, segments=tuple(rows))
                goals[s.index] = action
                mark(
                    trace,
                    "response-phase",
                    *vote,
                    "actor",
                    *(["timing"] if part["timing"] == "now" else []),
                )
            else:
                trace["reasons"].append("local-constraint")
        trace["after"] = goals[req.primary]
    return req, p, traces, goals, team


def project(intent, p, goals, limits):
    index = intent["decision8c"]["primary"]
    goal = goals[index]
    if limits.role or limits.mode != "auto":
        return
    if intent["read_only"]:
        if (
            p.get("read_goal8f")
            and goal in RESPOND
            and intent["decision8c"]["next"] in ("research", "answer")
            and not intent["visual"]
            and intent["category"] != "discovery"
        ):
            action = "research" if goal == "test" else goal
            intent.update(
                action=action, primary_goal=action, role=RESPOND[goal], stages=[action]
            )
    elif (
        goal == "fix"
        and intent["primary_goal"] == "implementation"
        and intent["category"] == "implementation"
    ):
        intent.update(
            category="debugging",
            primary_goal="debugging",
            delegation_category="debugging",
        )
