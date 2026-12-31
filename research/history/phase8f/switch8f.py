"""Private, task-scoped selection between a controlled model pair.

Selection observes task state, never contributes permissions or proof. No RPC/data
from the composer can install a session. Thresholds come from calibrate().
"""

import re
from contextlib import contextmanager
from contextvars import ContextVar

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
    if strategy not in ("K", "direct", "fixed", "hold"):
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


def select(intent, pool, chosen, effort, text, *, manual=False, mode="auto"):
    active = _CURRENT.get()
    if active is None or manual or mode != "auto" or chosen not in PAIR:
        return chosen, effort, {"reason": "manual" if manual else "native"}
    previous, strategy, score = active
    prior = previous.get("selected")
    level = difficulty(intent, text)
    valid = score is not None
    applied = False
    if strategy == "fixed":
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
        if (
            score is not None
            and down < level < up
            and all(name in pool for name in PAIR)
        ):
            # RouteLLM signal tests model selection only. No Codex win estimate.
            applied = True
            proposed, reason = (ASTRA if score >= 0.5 else SOL), "experimental-R"
    if proposed not in pool:
        proposed, reason = chosen, "availability"
    if desired not in pool[proposed]["efforts"]:
        proposed, desired, reason, applied = chosen, effort, "unsupported-effort", False
    prior_reason = previous.get("last_switch")
    return (
        proposed,
        desired,
        {
            "reason": reason,
            "strategy": strategy,
            "level": level,
            "last_switch": reason if prior and proposed != prior else prior_reason,
            "R_valid": valid,
            "R_applied": applied,
            "base_model": chosen,
            "base_effort": effort,
        },
    )
