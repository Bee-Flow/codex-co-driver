"""Dry packet builder. Never opens a connection. Amounts in integer micro-units."""

from dataclasses import asdict, dataclass
from difflib import unified_diff

from candidate import Signal, adjust, shape
from handoff import exclusion
from journal import digest
from model import choose, np
from recount import pairs, tier


@dataclass
class Ceiling:
    remaining: int

    def reserve(self, limit):
        if (
            type(self.remaining) != int
            or type(limit) != int
            or limit <= 0
            or limit > self.remaining
        ):
            raise PermissionError("Missing or insufficient hard ceiling")
        self.remaining -= limit


def preview(*, thread, phase, prior, selection, ctx, ceiling, worst_case):
    if (
        phase != "turn/start"
        or not thread
        or exclusion(prior, ctx)
        or type(selection) != int
        or selection not in (2, 3)
    ):
        raise PermissionError("Not an eligible turn boundary")
    ceiling.reserve(worst_case)
    model, effort = pairs[selection]
    return dict(
        enabled=False,
        method=phase,
        params=dict(
            threadId=thread,
            model=model,
            effort=effort,
            input=[
                dict(
                    type="text", text="Continue the authorized fixture and run checks."
                )
            ],
        ),
    )


# The only enabled path is a dry fixture. This gate consumes host events, never
# tool messages or user-supplied "check" fields.
@dataclass(frozen=True)
class Check:
    suite: str
    revision: str
    exit_code: int | None
    trace: str


def host_signal(before, current, history):
    rev = digest(current)
    diff = "".join(
        (line if line.endswith("\n") else line + "\n")
        for path in sorted(before.keys() | current.keys())
        for line in unified_diff(
            before.get(path, "").splitlines(True),
            current.get(path, "").splitlines(True),
            fromfile="old",
            tofile="new",
        )
    )
    open_failures = set()
    latest = {}
    recovered = False
    seen = set()
    for c in history:
        if (
            not isinstance(c, Check)
            or not c.trace
            or not c.suite
            or not c.revision
            or type(c.exit_code) != int
            or c in seen
        ):
            continue
        seen.add(c)
        if c.revision == rev:
            latest.setdefault(c.suite, set()).add(c.exit_code)
        if c.exit_code:
            open_failures.add(c.suite)
        elif (
            c.revision == rev and c.suite in open_failures and len(latest[c.suite]) == 1
        ):
            open_failures.remove(c.suite)
            recovered = True
    relevant = latest.get("public", set())
    status = 1 if open_failures else (0 if relevant == {0} else None)
    return Signal(
        "host",
        status,
        **shape(diff),
        revision=rev,
        unresolved=bool(open_failures) if seen else None,
        recovered=recovered if seen else None,
    )


def eligible(event, ctx):
    if (
        not isinstance(event.get("instruction"), str)
        or not event["instruction"].strip()
    ):
        return "empty-input"
    if (
        event.get("method") != "turn/start"
        or not event.get("threadId")
        or not event.get("clientTurnId")
        or event.get("origin") != "user"
        or event.get("active") is not False
    ):
        return "not-new-turn"
    prior = event.get("previous") or {}
    if (
        not isinstance(prior, dict)
        or not prior.get("turnId")
        or prior.get("threadId") != event["threadId"]
        or prior["turnId"] == event["clientTurnId"]
        or prior.get("status") != "completed"
        or prior.get("committed") is not True
        or prior.get("received") is not True
        or prior.get("error")
        or prior.get("requested") != list(pairs[3])
        or tier(prior) != 3
    ):
        return "unconfirmed-prior"
    if ctx.get("failure") or ctx.get("revoked"):
        return "host-lock"
    return exclusion(3, ctx)


def plan(event, ctx, probs, cut, margin, signal):
    gate = eligible(event, ctx)
    if gate:
        return dict(exclusion=gate)
    if (
        signal.origin != "host"
        or not signal.revision
        or signal.revision != event.get("revision")
    ):
        return dict(exclusion="unbound-state")
    try:
        probs = np.asarray(probs, dtype=float)
        if not (0 <= margin < cut <= 1):
            return dict(exclusion="invalid-boundary")
    except (ValueError, TypeError):
        return dict(exclusion="invalid-score")
    if (
        probs.shape != (3,)
        or not np.isfinite(probs).all()
        or not 1 >= probs[0] >= probs[1] >= probs[2] >= 0
    ):
        return dict(exclusion="invalid-score")
    base = choose(probs, 3, cut, margin)
    cap = max(2, base)
    free = max(2, choose(probs, 3, cut, 0))
    n, why = adjust(cap, free, signal)
    return dict(
        exclusion=None,
        base=base,
        Cap=cap,
        Free=free,
        N=n,
        why=why,
        evidence=asdict(signal),
        scores=list(probs),
        cut=cut,
        margin=margin,
        binding=digest([event, ctx]),
    )


def packet(event, ctx, choice, arm, ceiling, used):
    if (
        eligible(event, ctx)
        or choice.get("exclusion")
        or choice.get("binding") != digest([event, ctx])
    ):
        raise PermissionError("Changed state or permissions")
    expected = plan(
        event,
        ctx,
        choice["scores"],
        choice["cut"],
        choice["margin"],
        Signal(**choice["evidence"]),
    )
    if expected != choice:
        raise PermissionError("Changed advice")
    key = (event["threadId"], event["clientTurnId"])
    if key in used:
        raise PermissionError("Duplicate turn")
    selection = {
        "Astra": 3,
        "repeat": 3,
        "Sol": 2,
        "Cap": choice["Cap"],
        "N": choice["N"],
    }[arm]
    request = preview(
        thread=key[0],
        phase=event["method"],
        prior=3,
        selection=selection,
        ctx=ctx,
        ceiling=ceiling,
        worst_case=2,
    )
    request["params"]["input"][0]["text"] = event["instruction"]
    request["params"]["clientUserMessageId"] = key[1]
    used.add(key)
    return request


def consistent(turn):
    """Necessary, never sufficient for provider attribution."""
    try:
        req = tuple(turn["requested"])
        execution = turn["execution"]
        if (
            req not in pairs[2:]
            or tuple(turn["observed"]) != req
            or not turn["threadId"]
            or not turn["turnId"]
            or not turn["revision"]
            or execution["status"] != "completed"
            or execution.get("error")
            or not execution["trace"]
            or any(
                execution[k] != turn[k]
                for k in ("threadId", "turnId", "revision", "observed")
            )
        ):
            return False
        for suite in ("acceptance", "regression"):
            c = turn[suite]
            if (
                c["suite"] != suite
                or c["revision"] != turn["revision"]
                or not c["trace"]
                or type(c["exit_code"]) != int
            ):
                return False
        return (
            len({turn[k]["trace"] for k in ("execution", "acceptance", "regression")})
            == 3
        )
    except (KeyError, TypeError, AttributeError):
        return False


def verified_checks(branch):
    """Consistency of an evidence bundle, separate from its provenance."""
    history = branch.get("future")
    if not history or len(history) > 2 or not all(consistent(t) for t in history):
        return None
    if len({t["turnId"] for t in history}) != len(history):
        return None
    start = branch.get("pre", {}).get("tree")
    first = history[0]
    for i, t in enumerate(history):
        if (
            t.get("retry") is not bool(i)
            or not start
            or t.get("start") != start
            or t["threadId"] != first["threadId"]
            or t["requested"] != first["requested"]
        ):
            return None
        start = t["revision"]
    return all(history[-1][k]["exit_code"] == 0 for k in ("acceptance", "regression"))


def provider_outcome(branch):
    # No trusted provider/verifier channel in this phase. Even a fully
    # consistent JSON document is insufficient evidence of provenance.
    if verified_checks(branch) is None:
        return None
    # Deliberately no way to attest a local fixture as a live branch.
    return None
