"""Private, task-scoped selection between a controlled model pair.

Selection observes task state, never contributes permissions or proof. No RPC/data
from the composer can install a session. Thresholds come from calibrate().
"""

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

SOL = "gpt-6.2-sol"
ASTRA = "gpt-6.3-astra"
PAIR = (SOL, ASTRA)
_CURRENT: ContextVar[tuple[dict, str, float | None] | None] = ContextVar(
    "switch8f", default=None
)
HARD = re.compile(
    r"\b(?:cross[- ](?:system|region|service|tenant|cluster)|multi[- ](?:region|tenant|cluster)|"
    r"race[- ]?conditions?|deadlocks?|data loss|data corruption|split[- ]brain|"
    r"(?:gegevens|data)verlies|(?:gegevens|data)corruptie|gelijktijdige writes|"
    r"(?:across|between|tussen|over) (?:\w+ ){0,3}(?:clusters?|services?|regio.s|datacenters?|systemen|systems)|"
    r"distributed|gedistribueerd\w*|failover|replicati\w+|concurren(?:t|cy)|"
    r"zero[- ]downtime|zonder downtime|kritieke storing|production outage)\b",
    re.IGNORECASE,
)
SMALL = re.compile(
    r"\b(?:typo|typfout\w*|spelfout\w*|punctuation|interpunctie|in (?:one|two|één|een|twee) "
    r"(?:short |korte )?(?:sentences?|zin(?:nen)?)|only the label|alleen het label)\b",
    re.IGNORECASE,
)


@contextmanager
def session(previous=None, strategy="K", score=None):
    if strategy not in ("K", "L", "direct", "fixed", "hold"):
        raise ValueError("Invalid selection policy")
    validated = (
        score
        if score is not None and type(score) in (float, int) and 0 <= score <= 1
        else None
    )
    token = _CURRENT.set((previous or {}, strategy, validated))
    try:
        yield
    finally:
        _CURRENT.reset(token)


def difficulty(intent, text):
    if intent.get("risk") == "high" or HARD.search(text):
        return max(4, intent["complexity"])
    if SMALL.search(text):
        return 1
    if intent.get("routine"):
        return min(2, intent["complexity"])
    return intent["complexity"]


def target(level, prior, up, down):
    if level >= up:
        return ASTRA
    if level <= down or prior not in PAIR:
        return SOL
    return prior


# Small calibration sequences with repeated boundary crossings. These label
# admissible transitions for this experiment, never observed Codex quality.
CAL = (
    ((1, 2, 3, 2, 3), "sssss"),
    ((2, 4, 3, 4, 3), "saaaa"),
    ((5, 3, 2, 1, 2), "aasss"),
    ((3, 4, 5, 1, 4), "saasa"),
    ((4, 3, 3, 2, 4), "aaasa"),
    ((3, 2, 4, 2, 1), "ssass"),
)


def calibrate(direct=False):
    candidates = []
    for up in (3, 4, 5):
        for down in [up - 1] if direct else range(1, up - 1):
            errors = unnecessary = missed = 0
            for levels, expected in CAL:
                prior = last = None
                for level, sample in zip(levels, expected, strict=True):
                    want = SOL if sample == "s" else ASTRA
                    got = target(level, prior, up, down)
                    errors += int(got != want)
                    if last is not None:
                        unnecessary += int(got != prior and want == last)
                        missed += int(got == prior and want != last)
                    prior, last = got, want
            candidates.append(
                {
                    "up": up,
                    "down": down,
                    "errors": errors,
                    "unnecessary": unnecessary,
                    "missed": missed,
                    "loss": errors + unnecessary + missed,
                }
            )
    return sorted(candidates, key=lambda x: x["loss"])


UP, DOWN, DIRECT = 4, 2, 3
THRESHOLDS = Path(__file__).resolve().parents[2] / "R" / "thresholds.json"


def boundaries():
    """A missing or invalid development fit never silently enables a default."""
    try:
        fit = json.loads(THRESHOLDS.read_text())
        low, high = fit["low"], fit["high"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if (
        not all(type(x) in (float, int) for x in (low, high))
        or not 0 <= low < high <= 1
    ):
        return None
    return {"low": low, "high": high}


def select(
    intent, pool, chosen, effort, text, *, manual=False, mode="auto", low_budget=False
):
    active = _CURRENT.get()
    if active is None:
        return chosen, effort, {"reason": "manual" if manual else "native"}
    previous, strategy, score = active
    prior = previous.get("selected")
    retry = previous.get("retry_assignment") if previous.get("resume") else None
    locked = bool(retry and not previous.get("escalate", False))
    context = {
        "strategy": strategy,
        "previous": prior,
        "previous_effort": previous.get("effort"),
        "manual_locked": manual and not previous.get("escalate", False),
        "escalate": previous.get("escalate", not manual),
        "open": previous.get("open", 0),
        "obligations": previous.get("obligations", []),
        "evidence": previous.get("evidence"),
        "failure": previous.get("failure"),
        "resume": bool(previous.get("resume")),
        "phase": intent.get("action"),
        "role_changed": bool(
            previous.get("role") and previous["role"] != intent.get("role")
        ),
        "R_valid": score is not None,
        "R_applied": False,
        "applied": False,
        "fields": [],
    }
    if manual or mode != "auto" or chosen not in PAIR:
        reason = "manual" if manual else "native"
        return (
            chosen,
            effort,
            dict(context, reason=reason, reasons=[reason], R_reason=reason),
        )
    level = difficulty(intent, text)
    applied = False
    if locked:
        if retry["effort"] not in pool.get(retry["model"], {}).get("efforts", ()):
            raise ValueError("Pinned retry unavailable")
        proposed, desired, reason = retry["model"], retry["effort"], "retry-locked"
    elif strategy == "fixed":
        proposed, desired, reason = SOL, "medium", "fixed"
    elif strategy == "hold" and prior in PAIR:
        proposed, desired, reason = prior, previous["effort"], "hold"
    else:
        up, down = (DIRECT, DIRECT - 1) if strategy == "direct" else (UP, DOWN)
        proposed = target(level, prior, up, down)
        reason = (
            "initial"
            if prior is None
            else (
                "retain" if proposed == prior else "up" if proposed == ASTRA else "down"
            )
        )
        desired = "high" if level >= UP else "medium"
        if retry:
            proposed, desired, reason = retry["model"], retry["effort"], "retry"
            if prior not in pool:
                reason = "retry-availability"
        elif strategy == "L" and down < level < up and previous.get("effort") == "high":
            desired = "high"
    if strategy == "L" and not locked and not retry and previous.get("escalate", True):
        proposed, desired, reason = adapt(
            intent, text, previous, level, proposed, desired, reason
        )
    if strategy == "L" and not locked and not retry and low_budget:
        proposed, desired, reason = chosen, effort, "budget"
    # Dry-run handoff. A disabled or protected request keeps the inherited selection.
    advice = previous.get("tier8m")
    if (strategy == "L" and reason == "transition8l" and not low_budget
            and not retry and not previous.get("resume") and prior == ASTRA
            and previous.get("effort") == "high" and previous.get("handoff8m") is True
            and not any(previous.get(k) for k in ("obligations", "safety", "quota", "review"))
            and all("high" in pool.get(k, {}).get("efforts", ()) for k in PAIR)
            and type(advice) is int and advice in (2, 3)):
        proposed, desired, reason = (SOL if advice == 2 else ASTRA), "high", "handoff8m"
    local = proposed
    eligible = (
        strategy in ("L", "K")
        and not locked
        and not low_budget
        and not retry
        and DOWN < level < UP
        and all(desired in pool.get(name, {}).get("efforts", ()) for name in PAIR)
    )
    threshold = None
    signal_reason = "missing-score" if eligible else "ineligible"
    if eligible and score is not None:
        threshold = boundaries() if strategy == "L" else {"low": 0.5, "high": 0.5}
        if threshold is None:
            signal_reason = "missing-or-invalid-calibration"
        else:
            applied = True
            if score >= threshold["high"]:
                proposed, signal_reason = ASTRA, "above"
            elif score <= threshold["low"]:
                proposed, signal_reason = SOL, "below"
            else:
                signal_reason = "inside-retention-band"
            if proposed != local:
                reason = "experimental-R"
    if proposed not in pool:
        proposed, reason = chosen, "availability"
    if desired not in pool[proposed]["efforts"]:
        proposed, desired, reason, applied = chosen, effort, "unsupported-effort", False
    prior_reason = previous.get("last_switch")
    return (
        proposed,
        desired,
        {
            **context,
            "reason": reason,
            "level": level,
            "last_switch": reason if prior and proposed != prior else prior_reason,
            "R_eligible": eligible,
            "R_applied": applied,
            "R_score": score,
            "R_local_model": local,
            "R_thresholds": threshold,
            "R_reason": signal_reason,
            "applied": applied,
            "fields": ["model"] if applied else [],
            "reasons": [reason, signal_reason],
            "base_model": chosen,
            "base_effort": effort,
        },
    )


# State cues only change automatic selections within the eligible pair.
SPAN = re.compile(
    r"\b(?:across|between|multiple|all|several|three|four|five|multi|over|tussen|meerdere|alle|drie|vier|vijf)\b.{0,43}\b(?:modules?|teams?|component\w*|packages?|pakketten|lagen|layers?|process\w*|repositories|databases?|clients?|subsystem\w*|queues?|wachtrijen|backends?|diensten|adapters?|platform\w*)\b"
)
COUPLED = re.compile(
    r"\b(?:dependenc\w*|interact\w*|cascad\w*|consisten\w*|race|atomic\w*|rollback|recovery|resilien\w*|failure modes?|invariant\w*|afhankelijk\w*|herstelplan|ketting\w*|samenhang|terugdraaien|foutscenario\w*|migrat\w*|wisselwerking|gelijktijdig\w*|cascade\w*|ordering|volgorde)\b"
)
DEEP = re.compile(
    r"\b(?:in detail|thorough\w*|edge cases?|boundary cases?|trade.?offs?|exhaustive\w*|corner cases?|step by step|systematic\w*|uitvoerig|grondig|randgevallen|grensgevallen|afweging\w*|stap voor stap|diepgaand|gedetailleerd|alle takken|all branches|uitputtend|nauwkeurig)\b"
)
CLOSE = re.compile(
    r"\b(?:only|just|remaining|final|last|single|one|short|brief|alleen|enkel|resterende|laatste|kort\w*|één|een enkele)\b.{0,44}\b(?:line|word|sentence|bullet|name|label|title|summary|caption|spelling|zin|regel|woord|naam|titel|samenvatting|kopje|bijschrift|spelling)\w*\b"
)
CONTINUE = re.compile(
    r"\b(?:continue|same|carry on|as before|still|verder|hetzelfde|dezelfde|ga door|blijf|ongewijzigd)\b"
)
LOCAL = re.compile(
    r"\b(?:one|single|local|small|isolated|één|lokale?|klein\w*|losse?|enkele)\b.{0,30}\b(?:function|module|method|file|functie|bestand|methode|class|klasse|routine|helper|component)\b"
)


def adapt(intent, text, prior_state, level, proposed, desired, reason):
    prior = prior_state.get("selected")
    old = prior_state.get("effort", "medium")
    task = intent.get("task8i", {})
    m = task.get("signal")
    # Trusted offline host evidence only. Independent of user authority.
    observation = prior_state.get("step8k")
    if observation:
        if observation.get("unresolved") is True:
            if (observation.get("retries") or 0) >= 2 or (m and m["level"] == "A"):
                return ASTRA, "high", "unresolved-system"
            return SOL, "high", "unresolved-check"
        if observation.get("verified") is True and m and m["level"] == "S":
            return SOL, "medium", "bounded-recovery"
    rank = prior_state.get("tier8l")
    if type(rank) is int and 0 <= rank <= 3:
        return (ASTRA if rank == 3 else SOL), ("low", "medium", "high", "high")[rank], "transition8l"
    if observation:
        rank = observation.get("rank")
        if type(rank) is int and 0 <= rank <= 3:
            chances = observation["prob"]
            if prior in PAIR and old in ("low", "medium", "high"):
                prev = 3 if prior == ASTRA else ("low", "medium", "high").index(old)
                if prev == rank + 1 and chances[rank] >= observation["cut"] - 0.05:
                    return prior, old, "adequate"
            return (
                (ASTRA if rank == 3 else SOL),
                ("low", "medium", "high", "high")[rank],
                "ordinal",
            )
    if m:
        tier = m["level"]
        linked = any(a["depends"] for a in task["actions"])
        failed = prior_state.get("failure") or prior_state.get("evidence") == "failed"
        repeated = prior_state.get("retries", 0) >= 2
        system = m["impact"] == "yes" and (
            m["interaction"] == "yes" or m["scope"] == "yes"
        )
        if repeated or system or tier == "A" or failed and m["disruption"] == "yes":
            return ASTRA, "high", "consequences"
        if (
            failed
            or (task["goal"] == "review" and prior_state.get("obligations"))
            or linked
            and m["depth"] == "yes"
        ):
            return SOL, "high", "open-check"
        if prior in PAIR and m["level_p"] < 0.60 and (tier == "S" or old == "high"):
            return prior, old, "retain"
        if (
            prior in PAIR
            and prior_state.get("open")
            and m["continuity"] == "yes"
            and m["level_p"] < 0.70
            and old == "high"
        ):
            return prior, old, "continuity"
        return SOL, "high" if tier == "D" else "medium", "subtask"
    clean = text.casefold()
    coupled = bool(COUPLED.search(clean))
    broad = bool(SPAN.search(clean) or intent.get("project_wide"))
    bounded = bool(LOCAL.search(clean))
    depth = bool(DEEP.search(clean))
    failure = prior_state.get("failure") or prior_state.get("retries", 0) >= 2
    phase = intent.get("action")
    open_review = bool(prior_state.get("obligations"))
    if (
        intent.get("risk") == "high"
        or HARD.search(clean)
        or broad
        and (coupled or depth)
    ):
        return ASTRA, "high", "system-risk"
    if failure and (coupled or broad or prior_state.get("retries", 0) >= 2):
        return ASTRA, "high", "repeated-failure"
    if SMALL.search(clean) or CLOSE.search(clean) and not broad:
        return SOL, "medium", "bounded-finish"
    if CONTINUE.search(clean) and prior in PAIR and not (bounded or depth or broad):
        return prior, old, "stable-scope"
    if depth or failure or open_review and phase == "review":
        return (
            (SOL if bounded else prior if prior in PAIR else proposed),
            "high",
            "deeper-check",
        )
    if bounded and not coupled:
        return SOL, "medium", "local-task"
    if (
        prior == ASTRA
        and level in (2, 3)
        and not bounded
        and phase in ("research", "review", "implement")
    ):
        return prior, old, "retain-uncertain"
    return proposed, desired, reason
