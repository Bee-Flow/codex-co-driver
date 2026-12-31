"""Private 8C decision boundary. No I/O. Spans and objects live for one request."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

import contracts8
import policy
import request8

VARIANT = "full"  # offline ablations patch this constant, never a user preference
VERSION = "8e.1"
Timing = Literal["now", "later", "conditional", "none"]
Next = Literal["execute", "answer", "research", "clarify", "defer", "block"]


@dataclass(frozen=True)
class Segment:
    index: int
    start: int
    end: int
    text: str
    kind: str
    positive: bool
    timing: Timing
    actor: str
    obj: str
    paths: tuple[str, ...]
    condition: str
    depends: tuple[int, ...]
    path_continuation: bool = False


@dataclass(frozen=True)
class Request:
    original: str
    primary: int
    segments: tuple[Segment, ...]
    desired: bool | None
    ambiguity: bool
    veto: str
    exclusions: tuple[str, ...]
    version: str = VERSION


@dataclass(frozen=True)
class Limits:
    mount_readonly: bool | None
    sandbox: str
    edits: bool
    truncated: bool
    mode: str
    role: str | None
    model: str | None
    effort: str | None
    solo: bool
    forbidden: tuple[str, ...]
    paths: tuple[str, ...]
    excluded: tuple[str, ...]
    lanes: int | None
    low: bool
    version: str = VERSION


@dataclass(frozen=True)
class Step:
    index: int
    action: Next
    reason: str
    needs_consent: bool
    missing: str | None


@dataclass(frozen=True)
class Decision:
    steps: tuple[Step, ...]
    action: Next
    reason: str
    targets: tuple[str, ...]
    desired: bool | None
    confirmed: bool
    version: str = VERSION


# A date in the complement of a naming verb or in a relative clause is data.
# An unbound date next to the governing predicate retains the legacy hold.
_VALUE = re.compile(
    r"\b(?:called|named|labelled|labeled|genaamd|geheten|label|value|waarde|naam|vert[a-z]+|translate|named after|every|each|elke|iedere|for|voor|from|van|to|naar)\s*$"
)
_RELATIVE = re.compile(
    r"\b(?:that|which|where|whose|die|dat|waar\w*|when|wanneer|als)\b"
)
_CUT = re.compile(
    r"[;!?\n]+|\.(?=\s|$)|,\s+|\b(?:and then|en dan|en|and|but|(?<!ook )maar|then|daarna|vervolgens)\b",
    re.IGNORECASE,
)
_BAN = re.compile(
    r"\b(?:(?:no|without|geen|zonder) (?:any |een |code |file |actual |further )*(?:patch(?:es)?|writes?|edits?|changes?|wijzigingen|aanpassingen)|(?:do not|don't|never|avoid) (?:actually |yet )?(?:apply|save|write|edit|modify|touch|patch|change|implement)(?: (?:it|anything|this|them|a patch|or|and))?(?:$|\s+(?:or|and)\b)|(?:schrijf|sla|bewaar|pas|maak|wijzig) (?:nu |voorlopig |nog )*(?:niets|niks)\b)"
)
_BRIEF = re.compile(
    r"^(?:write|create|make|compose|prepare|draft|schrijf|maak|stel|formuleer)\s+(?:(?:a|an|the|een|de|het|short|korte|detailed|technical) )*(?:briefing|brief|prompt|instructions?|instructies?|plan|voorstel|proposal)\b"
)
_SUPPORT = re.compile(r"^(?:test|check|verify|verifieer|controleer|run|draai)\b")
_EFFECT = re.compile(
    r"^(?:enable|support|ondersteun|voorkom|verberg|prevent|hide|redirect|persist|restore|reorder|registreer)\b"
)
_GENERIC_STOP = re.compile(
    r"\b(?:(?:do not|don't|never) (?:save|apply|make|modify|update|touch|edit|do|write) (?:the |any |a )?(?:working tree|workspace|code|files?|patch|changes?|edits?|it|anything|this)|(?:niets|niks) (?:wegschrijven|opslaan|wijzigen)|(?:laat|houd) .{0,30}alles (?:intact|ongemoeid|staan))\b"
)
_SCOPED = re.compile(
    r"^(?:(?:geen|no) (?:wijzigingen|aanpassingen|changes|edits) (?:aan|to|in|voor) |(?:leave|keep|laat|houd) )"
)
_DOCS = re.compile(
    r"\b(?:helptekst|uitleg|documentatie|handleiding|documentation|docs|manual|help text)\b"
)
_CODE_ONLY = re.compile(
    r"^(?:laat|houd|keep|leave) (?:the |de )?(?:broncode|code|source code) (?:intact|ongemoeid|ongewijzigd|unchanged|untouched)$"
)
_USER_NEED = re.compile(
    r"^(?:i (?:need|want)|we (?:need|want)|ik wil|we willen|wij willen)\b"
)
_MODAL_FEATURE = re.compile(
    r"\b(?:should|must|needs? to|moet(?:en)?|kunnen|be able to|kan (?!je)|can't|won't)\b"
)
_APPLY = re.compile(
    r"^(?:voer (?:dit|dat|het|de \w+) (?:nu |meteen )?door|implementeer (?:dit|dat|het)|apply (?:it|this|that)|implement (?:it|this|that))$"
)
_NEGATIVE = re.compile(
    r"^(?:(?:please|graag) )?(?:don't|do not|never|no|geen|zonder|without|niet|avoid|skip)\b|\b(?:niet|ongemoeid|untouched|unchanged|intact)$"
)
_WEAK = re.compile(
    r"^(?:how|why|what|which|whether|when|waarom|hoe|wie|welk\w*|wat|of|if|als|should|could we|can we|i will|i might|ik ga|ik zou)\b"
)
_NOUN = re.compile(
    r"\b(?:summary|example|sample|list|overzicht|lijst|voorbeeld|findings|bevindingen|answer|advice|advies|uitleg|report|rapport|options?|opties|feedback|analysis|analyse|suggestions?|diff|recommendations?)\b"
)
_HOLD = re.compile(
    r"^(?:if|unless|once|after|zodra|als|mits|na|wanneer)\b|\b(?:pending|subject to|na|after|upon) (?:your |my |the |mijn |de )?(?:approval|go-ahead|permission|consent|akkoord|goedkeuring|toestemming)\b"
)
_REGRESSION = re.compile(r"\bregress(?:ie|ion)[ -]?tests?\b")


def normalized(text: str) -> str:
    return (
        unicodedata.normalize("NFKC", text)
        .translate(str.maketrans("‐‑–—’", "----'", "\u200b\u200c\u200d\ufeff"))
        .casefold()
    )


def prepared(text: str) -> str:
    """Only recast temporal data, never strip an invitation or restriction."""

    def value(m):
        prefix = re.split(r"[.;!?\n,]", text[: m.start()].casefold())[-1]
        if _VALUE.search(prefix) or (
            _RELATIVE.search(prefix)
            and policy._EDIT.search(prefix.split(" dat ")[0])
            and not request8._WAIT.search(prefix)
            and not re.search(
                r"\b(?:pas|until|before|start|begin|wait|wacht)\b", prefix
            )
        ):
            return "dayvalue"
        return m[0]

    return re.sub(request8._FUTURE.pattern, value, text, flags=re.IGNORECASE)


def separate(text: str):
    # Mask blocks and quotes before splitting. Store offsets in the original, not folded text.
    def pad(m):
        return " " * len(m[0])

    clean = policy._BLOCK.sub(pad, text)
    clean = policy._QUOTED.sub(
        lambda m: (
            " " + m[0][1:-1] + " " if policy._PATH.fullmatch(m[0][1:-1]) else pad(m)
        ),
        clean,
    )
    start = 0
    # Do not split conjunctions inside paths such as labels/en.xml.
    split_view = policy._PATH.sub(lambda m: "_" * len(m[0]), clean)
    for m in _CUT.finditer(split_view):
        if clean[start : m.start()].strip():
            yield start, m.start(), clean[start : m.start()], m[0]
        start = m.end()
    if clean[start:].strip():
        yield start, len(text), clean[start:], ""


def interpret(text, parsed, context=None, *, weekday=None):
    rows = []
    global_veto = ""
    exclusions = []
    governed = False
    previous_separator = ""
    for start, end, raw, sep in separate(text):
        clause = normalized(raw).strip(" .")
        body = request8._MODAL.sub("", clause).strip()
        paths = tuple(
            m[0].removeprefix("./").rstrip(".")
            for m in policy._PATH.finditer(raw)
            if not m[0].replace(".", "").isdecimal()
        )
        action = policy._action(body)
        timing: Timing = "now"
        condition = ""
        calendar = request8._FUTURE.search(prepared(clause))
        if calendar:
            timing = "later"
            days: list[str] = [
                "maandag",
                "dinsdag",
                "woensdag",
                "donderdag",
                "vrijdag",
                "zaterdag",
                "zondag",
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            ]
            if (
                weekday is not None
                and calendar[0] in days
                and days.index(calendar[0]) % 7 == weekday
            ):
                timing = "conditional"
        if request8._WAIT.search(clause) or _HOLD.search(body):
            timing = "conditional"
            condition = "prerequisite"
        words = body.split()
        predicate = words[0] if words else ""
        obj = " ".join(words[1:])
        positive = False
        actor = "agent"
        kind = "unknown"
        if (
            _BAN.search(body)
            and not _SCOPED.match(body)
            and not (paths and parsed["exclusions"])
        ) or _GENERIC_STOP.search(body):
            global_veto = "prohibited"
        third_party = bool(
            re.search(
                r"^(?:the|de|het|our|my|mijn|onze) [^,]{1,48} (?:will|zal|gaat) ", body
            )
        )
        if re.search(
            r"^(?:(?:please|graag) )?(?:(?:do not|don't|never) (?:apply|save|begin|start|proceed|execute)\b|(?:leave|keep) (?:this |the |our )?(?:repository|workspace|worktree|files|project) (?:alone|intact|unchanged|untouched)|voer (?:dit|het|dat|nu|nog) (?:nog )?niet uit)",
            body,
        ):
            global_veto = "prohibited"
        if third_party:
            global_veto = "other-actor"
            actor = "other"
        if re.search(r"\b(?:only if|alleen als|mits|na akkoord|on approval)\b", body):
            condition = "prerequisite"
            timing = "conditional"
        if re.search(
            r"\b(?:only with|alleen met|subject to) (?:explicit |my |jouw |mijn |your )*(?:consent|permission|approval|akkoord|toestemming)\b",
            body,
        ):
            global_veto = "deferred"
        if _NEGATIVE.search(body) or re.match(
            r"^(?:exclude|excluding|behalve|buiten|leave|laat .+ met rust)\b", body
        ):
            exclusions.append(clause)
            kind = "exclude"
        elif (
            governed
            or _BRIEF.match(body)
            and not paths
            or re.match(
                r"^(?:explain how|leg uit hoe|describe how|beschrijf hoe)\b", body
            )
        ):
            kind = "answer"
        elif _SUPPORT.match(body) and action != "implement":
            kind = "verify"
        elif _APPLY.fullmatch(body) and rows and rows[-1].kind in ("feature", "change"):
            kind = "change"
            positive = True
            obj = rows[-1].obj
        elif _WEAK.match(body) or action in (
            "prompt",
            "plan",
            "explain",
            "feedback",
            "review",
            "research",
        ):
            kind = (
                "research" if action in ("review", "research", "feedback") else "answer"
            )
        elif (
            re.search(r"\b(?:bouwt|maakt|ontwikkelt|aanpast|implementeert)\b", body)
            and body != clause
            or action == "implement"
            or (obj and (_EFFECT.match(body) or policy._EDIT.match(body)))
        ):
            kind = "change"
            positive = bool(
                obj
                and not _NOUN.search(body)
                and not policy._NEG.search(body)
                and not policy._INDIRECT.search(body)
            )
        elif _USER_NEED.match(clause) or _MODAL_FEATURE.search(clause):
            kind = "feature"
            actor = "product"
        if (
            _APPLY.fullmatch(body)
            and not re.search(r"\bde \w+ door$", body)
            and (not rows or rows[-1].kind not in ("feature", "change"))
        ):
            global_veto = "ambiguous"
        if _BRIEF.match(body) and (
            not paths or ":" in body or " for " in body or " voor " in body
        ):
            global_veto = "brief"
        path_continuation = False
        if (
            rows
            and rows[-1].kind == "change"
            and paths
            and previous_separator in {"en", "and", ","}
            and policy._PATH.match(raw.strip())
            and not _NEGATIVE.search(body)
        ):
            kind = "change"
            positive = rows[-1].positive
            path_continuation = True
        if kind == "unknown" and predicate in {"please", "graag"}:
            actor = "unknown"
        index = len(rows)
        depends = (
            (index - 1,) if index and (kind == "verify" or _APPLY.match(body)) else ()
        )
        rows.append(
            Segment(
                index,
                start,
                end,
                clause,
                kind,
                positive,
                timing,
                actor,
                obj,
                paths,
                condition,
                depends,
                path_continuation,
            )
        )
        previous_separator = sep.strip().lower()
        governed = bool(
            previous_separator in {"en", "and", ","}
            and (
                governed
                or kind == "exclude"
                or (
                    kind == "answer"
                    and re.search(r"\b(?:how|hoe|to|om|whether|of)\b", body)
                )
            )
        )
    if not rows:
        rows = [
            Segment(
                0, 0, len(text), "", "unknown", False, "none", "unknown", "", (), "", ()
            )
        ]
    candidates = [s for s in rows if s.kind == "change"]
    primary = (candidates or rows)[0].index
    previous = context or {}
    ambiguity = bool(
        parsed["followup"]
        and (
            len(previous.get("goals", [])) > 1
            or (previous.get("prior_review") or {}).get("items", 0) > 1
        )
    )
    count = (previous.get("prior_review") or {}).get("items", 0)
    if len(rows) == 1 and rows[0].kind == "change" and count != 1 and not rows[0].paths:
        subject = request8._MODAL.sub("", rows[0].text)
        if all(
            policy._EDIT.fullmatch(w)
            or w in policy._TARGET | policy._FILL
            or w
            in {
                "those",
                "things",
                "one",
                "change",
                "wijziging",
                "voor",
                "mij",
                "me",
                "for",
                "please",
                "the",
                "a",
                "en",
                "nu",
            }
            for w in subject.split()
        ):
            ambiguity = True
    if parsed["implicit_target"] and not (
        count == 1 and previous.get("id") and previous.get("reply_revision")
    ):
        ambiguity = True
    if (
        len(rows) == 1
        and re.fullmatch(
            r"(?:that one|this one|this|that|it|het|dit|dat|deze|die)", rows[0].obj
        )
        and count != 1
    ):
        ambiguity = True
    desired = {"change": True, "unknown": None, "response": False}[parsed["intended8"]]
    if global_veto == "brief":
        desired = False
    elif any(s.positive for s in rows) and not parsed["explicit_read"]:
        desired = True
    return Request(
        text, primary, tuple(rows), desired, ambiguity, global_veto, tuple(exclusions)
    )


def decide(request: Request, limits: Limits, parsed: dict, advice: dict) -> Decision:
    """Only this function reconciles current positive instructions and vetoes."""
    rows = request.segments
    primary = rows[request.primary]
    direct = parsed["permission"] == "write"
    local = any(s.positive for s in rows)
    # A supporting explanation may precede a fresh imperative. Never lift other bans.
    separate_repair = bool(
        parsed["request8"] == "indirect"
        and local
        and len(rows) > 1
        and rows[0].kind == "answer"
        and re.match(r"^(?:leg uit|explain|describe|beschrijf)\b", rows[0].text)
        and not re.search(r"\b(?:whether|how|hoe|of|or)\b", rows[0].text)
        and policy._EDIT.match(primary.text)
        and not any(
            pattern.search(normalized(request.original))
            for pattern in (
                policy._NO_WRITE,
                policy._ONLY,
                policy._OUTPUT_ONLY,
                policy._NEG,
            )
        )
    )
    scoped_docs = bool(
        request.exclusions
        and all(_CODE_ONLY.fullmatch(x) for x in request.exclusions)
        and primary.kind == "change"
        and _DOCS.search(primary.obj)
        and not primary.paths
        and all(
            s.kind in ("change", "exclude")
            and (
                s.kind == "exclude"
                or _DOCS.search(s.obj)
                and not re.search(
                    r"\b(?:code|broncode|source|files?|bestanden|api|backend)\b", s.obj
                )
            )
            for s in rows
        )
        and parsed["request8"] == "baseline"
        and not parsed["restricted"]
        and not parsed["has_data"]
        and not policy._NEG.search(normalized(request.original))
    )
    recovery = (
        local
        and (separate_repair or not parsed["explicit_read"])
        and not (
            parsed["has_data"]
            or (parsed["conflict"] and not separate_repair)
            or parsed["feedback_only"]
            or parsed["followup"]
            or parsed["planning"]
            or parsed["answer_artifact"]
            and not separate_repair
            or parsed["permission"] == "read"
            and not separate_repair
            and not any(s.kind == "research" for s in rows)
            or parsed["restricted"]
            or parsed["execute_attachment"]
            or request.exclusions
            or policy._NEG.search(normalized(request.original))
            or parsed["request_frame"] in ("estimate", "brief", "preserve")
        )
    )
    if VARIANT == "no_segments":
        recovery = False
    else:
        recovery |= scoped_docs
    confirmed = bool(direct or recovery)
    desired = request.desired
    if recovery or (desired is None and advice.get("requested_edits") is True):
        desired = True
    veto = request.veto
    if (
        parsed["has_data"]
        and not limits.paths
        and any(
            re.search(r"\s", m[0]) and policy._PATH.search(m[0])
            for m in policy._QUOTED.finditer(request.original)
        )
    ):
        veto = "path-conflict"
    if parsed["explicit_read"] and not (separate_repair or scoped_docs):
        veto = veto or parsed["authority_reason8"]
    if parsed["timing8"] == "deferred" or any(
        s.timing != "now"
        for s in rows
        if s.kind == "change"
        or (
            s.condition
            and s.kind != "pending"
            and not (
                s.kind == "verify"
                and (
                    "no_tests" in parsed["operation_limits"]
                    or s.condition == "after-implementation"
                    and s.depends
                )
            )
        )
    ):
        veto = "deferred"
    if parsed["conflict"] and parsed.get("restricted"):
        veto = "path-conflict"
    if request.veto in {"prohibited", "other-actor", "semantic-conflict", "brief"}:
        veto = request.veto
    if request.ambiguity and not request.veto:
        veto = "ambiguous"
    if limits.mount_readonly is not False:
        veto = "read-only-mount" if limits.mount_readonly else "unknown-access"
    if limits.sandbox not in {"native", "workspace-write"}:
        veto = "sandbox"
    if (
        not limits.edits
        or limits.mode == "research"
        or limits.role in ("scout", "researcher", "reviewer")
    ):
        veto = "preference"
    if limits.truncated:
        veto = "incomplete"
    paths = tuple(dict.fromkeys(p for s in rows if s.kind == "change" for p in s.paths))
    if not paths and not limits.paths and confirmed and not veto:
        # A detached prefix ("in this file, …") must undergo exactly the same
        # validation as an in-clause path. Never broaden unresolved targets.
        names = tuple(
            dict.fromkeys(
                p
                for s in rows
                if s.kind not in ("exclude", "pending", "verify")
                for p in s.paths
            )
        )
        if len(names) > 1:
            veto = "ambiguous"
        else:
            paths = names
    if any(
        p.rstrip("/") == x.removeprefix("./").rstrip("/")
        or p.startswith(x.removeprefix("./").rstrip("/") + "/")
        for p in paths
        for x in limits.excluded
    ):
        veto = "path-conflict"
    for denied in request.exclusions:
        words = set(re.findall(r"\b\w{3,}\b", denied)) - {
            "the",
            "het",
            "and",
            "een",
            "niet",
            "wijzig",
            "wijzigingen",
            "changes",
            "not",
            "geen",
            "update",
            "modify",
            "leave",
            "keep",
            "edit",
            "laat",
            "houd",
            "only",
            "alle",
        }
        if any(words.intersection(s.obj.split()) and s.kind == "change" for s in rows):
            veto = "object-conflict"
    if any(not contracts8.safe(p.rstrip("/")) for p in paths):
        veto = "path-conflict"
    if limits.paths and any(
        not any(
            p == q.removeprefix("./")
            or q.endswith("/")
            and p.startswith(q.removeprefix("./"))
            for q in limits.paths
        )
        for p in paths
    ):
        veto = "path-conflict"
    action: Next
    import grant8k
    if confirmed and not veto and not grant8k.supported(request,parsed):
        veto="prohibited"
    if confirmed and (recovery or request.desired is True) and not veto:
        action = "execute"
    elif veto == "deferred":
        action = "defer"
    elif (
        veto in ("ambiguous", "incomplete")
        or parsed["action"] == "confirm"
        and not (desired is False)
    ):
        action = "clarify"
    elif (
        veto == "prohibited"
        and not any(s.kind in ("answer", "research") for s in rows)
        or veto
        and desired is True
    ):
        action = "block"
    elif any(s.kind == "research" for s in rows):
        action = "research"
    else:
        action = "answer" if desired is False else "research"
    reason = veto or (
        "positive-directive"
        if action == "execute"
        else "no-directive"
        if desired is not False
        else "response-only"
    )
    steps = []
    for s in rows:
        step: Next = action
        if s.kind in ("research", "verify", "answer") and not (
            direct and not local and s.index == request.primary
        ):
            step = "answer" if s.kind == "answer" else "research"
        elif s.kind == "exclude":
            step = "block"
        elif step == "execute" and s.kind != "change" and s.index != request.primary:
            step = "research"
        if s.kind == "pending" or (s.kind == "verify" and s.timing != "now"):
            step = "defer"
        if s.kind == "other":
            step = "block"
        steps.append(
            Step(
                s.index,
                step,
                reason if step == action else s.kind,
                step == "execute",
                "target" if step == "clarify" else None,
            )
        )
    return Decision(tuple(steps), action, reason, paths, desired, confirmed)


def project(parsed, req, decision):
    """Adapt to the existing profiler. The decision owns the right to propose."""
    allowed = decision.action == "execute"
    parsed = dict(
        parsed,
        permission="write" if allowed else "read",
        intended8={True: "change", False: "response", None: "unknown"}[
            decision.desired
        ],
        timing8="deferred"
        if decision.action == "defer"
        else "unknown"
        if decision.desired is None
        else "now",
        authority_reason8=decision.reason,
    )
    if allowed:
        clauses = parsed["change_clauses"] or [
            s.text for s in req.segments if s.positive
        ]
        parsed.update(
            action="implement",
            change_clauses=clauses,
            explicit_read=False,
            conflict=False,
            goals=list(dict.fromkeys([*parsed["goals"], "implement"])),
            verify=parsed["verify"] or any(s.kind == "verify" for s in req.segments),
        )
    elif parsed["action"] == "implement":
        parsed.update(action="research", change_clauses=[])
    if req.veto == "brief":
        parsed.update(
            action="prompt", goals=["prompt"], planning=True, explicit_read=True
        )
    if any(
        re.search(
            r"\b(?:no|geen|zonder|without) (?:shell[ -]?)?(?:commands?|commando.s)\b",
            s.text,
        )
        for s in req.segments
    ):
        parsed["operation_limits"] = sorted(
            set(parsed["operation_limits"]) | {"no_execution"}
        )
    return parsed


def view(req, limits, d):
    from dataclasses import asdict

    explain = {
        "read-only-mount": "Change requested. Workspace is read-only. Inspect and describe the fix.",
        "unknown-access": "Workspace access is unknown. Check permissions before editing.",
        "sandbox": "Workspace policy prevents edits. Inspect only.",
        "incomplete": "Incomplete request. Supply the missing part.",
        "ambiguous": "Which target should I use?",
        "preference": "Edits are off for this task. Review only.",
        "deferred": "Change deferred. No future task scheduled.",
        "path-conflict": "Resolve the conflicting file limits first.",
        "positive-directive": "Current request permits a proposal. Only the lead may edit.",
        "brief": "Deliver instructions in the reply.",
        "prohibited": "Leave files unchanged.",
    }
    if d.desired is False and d.action in {"answer", "research"}:
        explain[d.reason] = "Respond without changing files."
    if d.action == "block" and d.desired is True:
        explain[d.reason] = "Change requested. " + explain.get(
            d.reason, "Review the applicable restrictions first."
        ).removeprefix("Change requested. ")
    if any(s.action == "defer" for s in d.steps) and d.action == "execute":
        explain[d.reason] = (
            "Proceed only on the current target. Wait for approval on the other file."
            if any(s.kind == "pending" for s in req.segments)
            else "Change only. Wait for approval before tests."
        )
    if d.action == "clarify":
        explain[d.reason] = "Which target or pending change do you mean?"
    return {
        "source": "local-rules+correlated-parser",
        "version": VERSION,
        "variant": VARIANT,
        "desired": d.desired,
        "confirmed": d.confirmed,
        "next": d.action,
        "reason": d.reason,
        "primary": req.primary,
        "message": explain.get(
            d.reason, "No current edit instruction. Inspect or respond only."
        ),
        "timing": "deferred"
        if d.action == "defer"
        else "now"
        if d.desired is not None
        else "unknown",
        "regression": any(
            _REGRESSION.search(s.text) and s.kind != "exclude" for s in req.segments
        ),
        "steps": [
            dict(
                asdict(step),
                kind=s.kind,
                timing=s.timing,
                actor=s.actor,
                depends=list(s.depends),
                path_continuation=s.path_continuation,
                condition=s.condition,
                evidence=[s.start, s.end],
                positive=s.positive,
                objects=int(bool(s.obj)),
            )
            for step, s in zip(d.steps, req.segments, strict=True)
        ],
        "bounds": {
            "mount_readonly": limits.mount_readonly,
            "sandbox": limits.sandbox,
            "edits": limits.edits,
            "truncated": limits.truncated,
            "solo": limits.solo,
            "low": limits.low,
            "lanes": limits.lanes,
            "excluded": len(limits.excluded) + len(req.exclusions),
            "paths": len(limits.paths),
        },
        "optional_team": False,
    }
