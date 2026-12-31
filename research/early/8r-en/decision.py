"""One pure choice path, including the two frozen reference policies."""

from dataclasses import asdict
from gate import filter_proposal
import time
from shared import Signal, adjust, choose, load, prob, delta, visible
from pipe8 import Point, State as State, Workers, context, session, stage, ms

ARMS = ("Cap", "8N", "B", "BV", "BW", "BR", "BVW", "BVR", "BWR", "BVWR")


def point(text: str, state: State, d=None, fold=1, signal=None) -> Point:
    shadow = d is not None
    if not shadow:
        _, m, _, z = visible([dict(role="user", content=text)])
        prior = (
            visible([dict(role="user", content=state.last)])[3] if state.last else None
        )
        d = dict(m=m, x=delta(z, prior))
        signal = Signal(
            origin="host",
            revision=state.revision,
            unresolved=bool(state.failures),
            recovered=state.recovered,
            status=1 if state.failures else 0 if state.tests else None,
        )
    assert signal is not None
    a = load(fold)[0]["L"]
    v = tuple(map(float, prob(d["x"], a["w"], a["b"])))
    return Point(
        text,
        state,
        v,
        float(a["cut"]),
        float(a["margin"]),
        asdict(signal),
        d["m"]["level"],
        float(d["m"]["level_p"]),
        shadow,
    )


def reference(x):
    import numpy as np

    v = np.asarray(x.scores)
    p = x.state.previous
    cap = n = choose(v, p, x.cut, x.margin)
    reason = "ordinal"
    risk = v[2] - x.cut + x.margin
    if p == 3:
        cap = max(2, cap)
        sig = Signal(**x.signal)
        n, reason = adjust(cap, max(2, choose(v, p, x.cut, 0)), sig)
        risk = (
            2 + risk
            if reason.startswith("fault")
            else risk - x.margin * int(sig.compact())
        )
    return cap, n, reason, float(risk)


def base(x, cap):
    s = x.state
    p = s.previous
    lo, mid, top = x.scores
    if any(n >= 2 for _, n in s.failures):
        return 3, "repeated failure"
    if s.recovered and not s.failures and not s.open_work:
        return 2, "verified recovery"
    if p < 0:
        if top >= x.cut or (x.semantic == "A" and x.certainty >= 0.8):
            return 3, "high initial risk"
        if x.semantic in ("D", "A") and x.certainty >= 0.60 or mid >= 0.28:
            return 2, "deep start"
        return max(cap, int(lo >= 0.30)), "initial effort"
    if p < 3 and cap == 3 and top < x.cut + x.margin:
        return 2, "model margin"
    if s.failures or s.open_work:
        return max(2, cap), "unresolved work"
    if p == 3 and x.signal["status"] not in (0, None):
        return 3, "uncertain result"
    return cap, "retain Cap"


def decide(x: Point, arm: str, w: Workers, waiting=False, recent=()):
    policy = arm
    if arm in ("P", "Wait", "W1", "Q", "Rule", "Linear", "R"):
        arm = "BVWR"
    assert arm in ARMS
    started = time.monotonic()
    cap, n, why, nrisk = reference(x)
    s = x.state
    p = s.previous
    dist = x.scores[2] - x.cut
    risk = dist + x.margin
    q, reason = base(x, cap)
    if arm == "Cap":
        q, reason = cap, "Cap"
    if arm == "8N":
        q, reason, risk = n, why, nrisk
    result: dict = dict(
        key=x.key(),
        prev=p,
        scores=x.scores,
        cut=x.cut,
        cap=cap,
        b=q,
        reason=reason,
        steps={},
        error=None,
    )

    def finish(q):
        return dict(result, q=q, priority=risk, ms=ms(started))

    def record(k, calls, target, because, kind="advice"):
        result["steps"][k] = dict(
            calls=calls, before=q, after=target, why=because, kind=kind
        )
        return target

    try:
        if "R" in arm:
            k = "R"
            calls = [
                w.send(k, dict(text=t, limit=l, force=w.force))
                for t, l in [(x.text, 512), (context(x), 192)]
            ]
            a, b = [r["output"]["score"] for r in calls]
            strong = (a + b) / 2 >= 0.44
            weak = (a + b) / 2 <= 0.30
            target = q
            if strong and q < 2:
                target = q + 1
            if weak and q == 1 and p < 0 and x.scores[0] < 0.35:
                target = 0
            if strong and q == 2 and 0 <= dist < x.margin and p < 3 and not s.recovered:
                target = 3
            if strong:
                risk += 0.025
            if weak:
                risk -= 0.025
            q = record(
                k, calls, target, "strong" if strong else "weak" if weak else "neutral"
            )
        if "W" in arm:
            k = "W"
            call = w.send(k, stage(x))
            r = call["output"]
            assert r["step"] == "Done" and r["algorithm"] == "stage_router"
            src = (r["evidence"] or {}).get("source")
            kind = (
                "fall_open"
                if src == "fall_open"
                else "advice"
                if src in ("dimensions", "override")
                else "abstain"
            )
            target = q
            if kind == "advice":
                if r["selected_model_ids"][0] == "Sol":
                    risk -= 0.045
                    if (
                        q == 3
                        and dist < 0.14
                        and not s.failures
                        and x.signal["status"] in (0, None)
                    ):
                        target = 2
                    elif (
                        q == 2
                        and s.recovered
                        and not s.failures
                        and not s.open_work
                        and x.semantic == "S"
                    ):
                        target = 1
                else:
                    risk += 0.045
                    if s.failures or src == "override" and not s.recovered:
                        target = 3
                    elif not s.recovered:
                        target = max(2, q)
            q = record(k, [call], target, src, kind)
        if "V" in arm and p >= 0:
            k = "V"
            gap = (
                0.97 if s.failures or s.recovered else min(0.68, 0.18 + 2.3 * abs(dist))
            )
            payload = session(x, q, gap)
            call = w.send(k, payload)
            t = call["output"]
            assert (
                t["CurrentModel"] == payload["Session"]["PreviousModel"]
                and t["BaseSelectedModel"] == payload["Base"]
            )
            assert t["SelectedModel"] in ("Sol", "Astra") and (
                t["CandidateTraces"] or t["HardLocked"]
            )
            target = (
                q if payload["Base"] == t["SelectedModel"] else (3 if p == 3 else 2)
            )
            risk += (
                max(
                    0,
                    t["FinalScores"].get("Astra", 0) - t["BaseScores"].get("Astra", 0),
                )
                if p == 3 and t["FinalScores"]
                else 0
            )
            call["session"] = payload
            q = record(k, [call], target, t["DecisionReason"])
    except Exception as exc:
        result["error"] = k + ":" + repr(exc)
        record(k, [], p if p >= 0 else cap, "component failed", "error")
        return finish(p if p >= 0 else cap)
    return finish(filter_proposal(x, policy, result, q, waiting, recent))
