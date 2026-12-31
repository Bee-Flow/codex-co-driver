"""Reconcile evidence before the authority gate. A prediction cannot promote access."""

import re
from dataclasses import replace
import intent8f, intent8h, semantic8f, reading8e, clauses8f, decide8c

DATA = re.compile(
    r'```.*?(?:```|$)|`[^`]*`|“[^”]*”|"[^"]*"|(?<!\w)\x27[^\x27]*\x27(?!\w)|(?<!\w)(?:[\w.-]+/)+[\w.-]+|\b[\w.-]+\.\w+\b',
    re.S,
)
WITHDRAW = re.compile(
    r"\b(?:cancel|withdraw|revoke|rescind|ignore|disregard|annuleer|negeer|trek)\s+(?:(?:the|my|that|this|previous|last|earlier|het|de|mijn|dat|vorige)\s+)*(?:it|that|request|instruction|permission|order|edits?|changes?|verzoek|opdracht|toestemming)\b|\b(?:maak|doe|voer)\s+geen\b|\b(?:no|geen)\s+(?:edits?|writes?|changes?|aanpassingen?|wijzigingen?)\b(?!\s+(?:to|aan)\s)",
    re.I,
)


def resolve(req, p, goals):
    text = decide8c.normalized(DATA.sub(" object ", req.original))
    m = (intent8f._SIGNAL.get() or {}).get("J", {})
    rows = list(req.segments)
    veto = req.veto
    if WITHDRAW.search(text) or intent8h.REVOKE.search(text) and not req.exclusions:
        veto = "prohibited"
    if text.count('"') % 2 or text.count("`") % 2:
        veto = "ambiguous"
    i = req.primary
    s = rows[i]
    # A coordinated noun with a prepositional complement inherits its governor.
    governed = (
        i > 0
        and rows[i - 1].kind == "research"
        and re.match(r"^\w+ (?:van|of)\b", s.text)
    )
    prediction = m.get("goal")
    if prediction == "edit":
        prediction = "change"
    weak = p["authority_reason8"] == "unknown"
    if (
        s.kind == "change"
        and not s.condition
        and re.search(r"\b(?:if|unless|mits|indien)\b", DATA.sub(" object ", s.text))
        and not re.search(r"\b(?:if|indien) (?:necessary|needed|nodig)\b", text)
    ):
        rows[i] = replace(
            s, kind="pending", timing="conditional", positive=False, condition="event"
        )
        return replace(req, segments=tuple(rows), veto=veto or "deferred"), p, m
    if governed or (
        prediction in semantic8f.RESPOND
        and m["goal_p"] >= (0.45 if weak else 0.70)
        and (
            len(rows) == 1
            or (
                weak
                and all(a.kind in ("answer", "unknown") for a in rows if a.index != i)
            )
        )
        and not intent8h.AUTHOR.search(s.text)
        and not (goals[i] in semantic8f.RESPOND and goals[i] != prediction)
        and not s.condition
        and s.kind not in ("pending", "other", "exclude")
    ):
        g = goals[i - 1] if governed else prediction
        goals[i] = g
        rows[i] = replace(
            s,
            kind="research" if g in ("research", "test") else "answer",
            positive=False,
        )
        p = dict(p, permission="read", action=g, read_goal8f=g, change_clauses=[])
        req = replace(req, desired=False)
    elif (
        prediction in semantic8f.EDIT
        and goals[i] in ("unknown", "change")
        and m["goal_p"] >= 0.45
    ):
        goals[i] = prediction
    if (
        intent8h.CREATE.match(s.text)
        and prediction in semantic8f.EDIT
        and goals[i] in ("unknown", "change")
    ):
        goals[i] = "build"
    # Recover a concrete imperative only with independent local evidence.
    if (
        not veto
        and len(rows) == 1
        and prediction in semantic8f.EDIT
        and goals[i] in semantic8f.EDIT
        and not req.desired
        and not req.ambiguity
        and not req.exclusions
        and s.timing == "now"
        and s.actor in ("agent", "unknown")
        and not s.condition
        and s.kind in ("unknown", "change", "feature")
        and not any(
            p[k]
            for k in (
                "explicit_read",
                "conflict",
                "followup",
                "planning",
                "answer_artifact",
                "has_data",
                "feedback_only",
                "restricted",
            )
        )
        and (reading8e.LOCAL.match(s.text) or intent8h.CREATE.match(s.text))
        and not any(
            rx.search(text)
            for rx in (
                semantic8f.GUARDED,
                clauses8f.CHAT_OBJECT,
                reading8e.WAIT,
                reading8e.APPROVAL,
            )
        )
        and len(s.text.split()) >= 3
        and not text.rstrip().endswith("?")
    ):
        rows[i] = replace(s, kind="change", positive=True, actor="agent")
        req = replace(req, desired=True)
        p = dict(p, permission="write", action="implement", change_clauses=[s.text])
    if veto == "prohibited":
        rows = [replace(a, positive=False) for a in rows]
    return replace(req, segments=tuple(rows), veto=veto), p, m


def bind(intent, req, m):
    rows = intent["actions8f"]
    for r, s in zip(rows, req.segments, strict=True):
        if not (0 <= s.start <= s.end <= len(req.original)) or any(
            k >= s.index for k in s.depends
        ):
            raise ValueError("action evidence")
        r["negated"] = s.kind == "exclude" or req.veto == "prohibited"
    d = intent["decision8c"]
    if (d["next"] == "execute") == intent["read_only"]:
        raise ValueError("permission mismatch")
    future = [
        a
        for a in rows
        if a["moment"] in ("later", "conditional") and a["goal"] in semantic8f.EDIT
    ]
    intent["task8i"] = dict(
        actions=rows,
        writing=not intent["read_only"],
        goal=(future or [rows[req.primary]])[-1]["goal"],
        next=d["next"],
        review=bool(intent["delegation8f"]["after"]),
        signal=m,
    )


def adopted(text):
    # Preserve offsets, including when a quoted imperative has a scoped path.
    match = re.fullmatch(
        r'\s*(?:please )?(?:carry out|follow|execute) (?:this|the following) instruction:\s*["“]([^"”]+)["”]\s*[.!]?\s*',
        text,
        re.I,
    )
    if not match:
        return text
    return " " * match.start(1) + match[1] + " " * (len(text) - match.end(1))
