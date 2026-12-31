"""Model inputs are derived exclusively from the visible prefix. No grants here."""

from common import en, np, legacy, predict, state
from dataclasses import dataclass
from functools import lru_cache
import json, re


@dataclass(frozen=True)
class Evidence:
    goal: str
    current: str
    action: str
    outcome: str
    status: int | None
    unresolved: bool | None
    retries: int | None
    verified: bool | None
    prior: tuple | None
    provenance: tuple

    def failure(self):
        return self.unresolved is True


def extract(messages, prior=None):
    t, h = legacy(messages)
    users = [m["content"] for m in messages if m["role"] == "user"]
    current = users[-1] if users else t
    # Strip templating only for a complete leading, structurally delimited field.
    field = re.match(r"^\s*<([a-zA-Z_]+)>(.*?)</\1>", current, re.S)
    goal = users[0] if users else t
    if field:
        current = field[2].strip()
    action = outcome = ""
    status = failed = retries = verified = None
    origin = {}
    for m in messages:
        role = m["role"]
        if role == "user":
            action = outcome = ""
            status = failed = retries = verified = None
            origin = {"goal": "first user", "current": "last user"}
        if role == "assistant":
            calls = [v.get("function", {}) for v in m.get("tool_calls") or []]
            if m.get("function_call"):
                calls.append(m["function_call"])
            vs = []
            for call in calls:
                raw = call.get("arguments", "")
                try:
                    args = json.loads(raw)
                    raw = (
                        " ".join(map(str, args.values()))
                        if isinstance(args, dict)
                        else raw
                    )
                except (ValueError, TypeError):
                    pass
                vs.append(str(call.get("name", "")) + " " + str(raw))
            action = " ".join([str(m.get("content") or ""), *vs]).strip()
            if action:
                origin["action"] = "assistant+calls"
        if role == "tool":
            outcome = str(m.get("content") or "")
            origin["outcome"] = "tool"
            match = re.match(r"^\s*<returncode>(-?\d+)</returncode>", outcome)
            status = int(match[1]) if match else None
            if status is not None:
                origin["status"] = "tool return code"
            # Typed host measurements only. A successful shell command cannot certify completion.
            if type(m.get("check")) == bool:
                verified = m["check"]
                failed = not verified
                origin["verified"] = origin["unresolved"] = "host check"
            if type(m.get("retry")) == int and m["retry"] >= 0:
                retries = m["retry"]
                origin["retries"] = "host retry ledger"
    if prior:
        origin["prior"] = "receipt"
    return Evidence(
        goal,
        current,
        action,
        outcome,
        status,
        failed,
        retries,
        verified,
        prior,
        tuple(sorted(origin.items())),
    )


@lru_cache(maxsize=256)
def vec(t):
    return en.normalize(en.vector(t)[0]) if t else np.zeros(384, dtype=np.float32)


def representation(e, old=False):
    q = vec(e.current)
    a = vec(e.action)
    o = vec(e.outcome)
    # Current evidence and original objective occupy separate channels.
    m, n = predict(e.current, e.action, e.failure())
    x = np.r_[
        q * 0.45,
        a,
        o,
        float(bool(e.action)),
        float(bool(e.outcome)),
        float(e.status is not None and e.status != 0),
        a @ q,
        o @ q,
        a @ o,
        np.log1p(len(e.action)) * 0.15,
        np.log1p(len(e.outcome)) * 0.10,
    ]
    return m, x


def legacy_features(t, h):
    return representation(Evidence(t, t, "", h, None, None, None, None, None, ()))[1]


def decision(x, fit):
    logits = x @ fit["weights"].T + fit["bias"]
    probs = 1 / (1 + np.exp(-np.clip(logits, -40, 40)))
    ordered = np.minimum.accumulate(probs)
    return int((ordered >= float(fit["cut"])).sum()), ordered.tolist()
