"""Private host builds advice. No provider, authorization or state mutation."""

from learn import risk, matrix
from model import np, prob, choose
from recount import L
from functools import lru_cache
import json

ARMS = ("L", "Cap", "Hold", "Top", "M", "NoChange", "Free")


@lru_cache(None)
def load(j):
    return (
        {
            s: dict(np.load(L / f"fit{j}{s}.npz", allow_pickle=False))
            for s in ("L", "N")
        },
        json.load(open("heads.json"))[str(j)],
    )


def exclusion(p, ctx):
    if p < 0:
        return "reset-or-missing"
    if p != 3:
        return "prior-not-astra"
    for k in (
        "manual",
        "resume",
        "retry",
        "safety",
        "quota",
        "low_budget",
        "review",
        "obligations",
    ):
        if ctx.get(k):
            return k
    for k in ("automatic", "available", "authorized", "supported"):
        if ctx.get(k) is not True:
            return k
    return None


SHADOW = dict(automatic=True, available=True, authorized=True, supported=True)


def decide(j, d, p, name, ctx):
    fits, heads = load(j)

    def probabilities(s):
        return prob(d["x" if s == "L" else "z"], fits[s]["w"], fits[s]["b"])

    v = probabilities("L")
    cut = float(fits["L"]["cut"])
    base = choose(v, p, cut, float(fits["L"]["margin"]))
    gate = exclusion(p, ctx)
    out = dict(
        prev=p,
        base=base,
        advice=base,
        excluded=gate,
        abstain=False,
        top=float(v[2]),
        flags=d["flags"],
    )
    if gate or name == "L":
        return out
    cap = max(2, base)
    if name == "Cap":
        return dict(out, advice=cap)
    if name == "Hold":
        return dict(out, advice=3)
    if name == "Free":
        return dict(out, advice=max(2, choose(v, p, cut, 0)))
    h = heads[name]
    top = probabilities("N")[2] if name == "NoChange" else v[2]
    X = matrix(name, top, d["static"][None, :], d["extra"][None, :])
    r = float(risk(X, h["model"])[0]) if h["model"] else None
    t = h["threshold"]
    out.update(risk=r, threshold=t, fallback=t is None)
    if t is None:
        return dict(out, advice=cap)
    ambiguous = name != "Top" and any(
        d["flags"][k] for k in ("pending", "stray", "unresolved", "conflict")
    )
    return dict(
        out,
        advice=2 if r <= t and not ambiguous else 3,
        abstain=ambiguous or t < r <= t + 0.05,
    )
