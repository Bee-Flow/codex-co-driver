"""Accounting for normalized final usage events. No rates are assumed."""

from dataclasses import dataclass
import math

FIELDS = (
    "inputTokens",
    "cachedInputTokens",
    "cacheWriteInputTokens",
    "outputTokens",
    "reasoningOutputTokens",
)


def tokens(d):
    x = tuple(d.get(k) for k in FIELDS)
    if any(type(n) != int or n < 0 for i, n in enumerate(x) if i != 2 or n is not None):
        raise ValueError("incomplete usage")
    if x[1] > x[0] or x[4] > x[3]:
        raise ValueError("inconsistent subsets")
    return x


def normalize(events, initial, reasoning_in_output=True):
    """One final record per unique turn. Keep a separate baseline per fork.
    last can be the last model request within a turn. Require a trusted turn
    aggregate to reconcile a reset or several requests within a turn."""
    prev = {k: tokens(v) for k, v in initial.items()}
    seen = {}
    out = []
    for e in events:
        thread = e["threadId"]
        key = (thread, e["turnId"])
        if key in seen:
            if seen[key] != e:
                raise ValueError("conflicting duplicate")
            continue
        seen[key] = e
        if thread not in prev:
            raise ValueError("fork baseline missing")
        use = e["tokenUsage"]
        last = tokens(use["last"])
        now = tokens(use["total"])
        delta = tuple(
            a - b if None not in (a, b) else None for a, b in zip(now, prev[thread])
        )
        reset = any(n is not None and n < 0 for n in delta)
        if reset:
            if not e.get("resetConfirmed"):
                raise ValueError("unknown reset")
            delta = now
        check = tokens(e["turnAggregate"]) if "turnAggregate" in e else last
        if delta != check or any(
            n is not None and m is not None and n < m for n, m in zip(delta, last)
        ):
            raise ValueError("unreconciled total vs last")
        prev[thread] = now
        i, c, w, o, r = delta
        out.append(
            dict(
                thread=thread,
                turn=e["turnId"],
                requested=e["requested"],
                observed=e["observed"],
                input=i,
                reportedCacheReads=c,
                billedCacheReads=e.get("billedCacheReads"),
                writes=w,
                output=o,
                reasoning=r,
                reasoningIncluded=reasoning_in_output,
                reset=reset,
                elapsed_ms=e["elapsed_ms"],
                retry=e["retry"],
                review=e.get("review"),
                switch=e.get("switch"),
                tools=e.get("tools"),
                billed=e.get("billed"),
            )
        )
    return out


@dataclass(frozen=True)
class Rate:
    fresh: float
    cached: float
    output: float
    write: float = 0.0  # separately reported incremental fee per written input token


def scenario(row, rate, assumed_reads=None):
    if rate is None:
        return None
    reads = row["reportedCacheReads"] if assumed_reads is None else assumed_reads
    writes = row["writes"]
    if reads is None or writes is None and rate.write:
        return None
    if not 0 <= reads <= row["input"]:
        raise ValueError("cache subset")
    chargeable = row["output"] + (0 if row["reasoningIncluded"] else row["reasoning"])
    return (
        (row["input"] - reads) * rate.fresh
        + reads * rate.cached
        + chargeable * rate.output
        + (writes or 0) * rate.write
    )


def per_success(branches):
    """All attempts, including failed ones. Unknown costs invalidate totals."""
    n = sum(x["verified"] is True for x in branches)
    costs = [x["cost"] for x in branches]
    if not n or any(v is None or not math.isfinite(v) or v < 0 for v in costs):
        return None
    return sum(costs) / n


def branch_total(rows, *, rates=None):
    """Sum disjoint turn invoices including retries, tools, review and switching.
    billed denotes incremental model-only cost, including cached input and reasoning.
    A reviewer billed as a separate turn must have zero external review fee.
    """
    if not rows:
        return None
    cost = 0
    seen = set()
    for r in rows:
        key = (r["thread"], r["turn"])
        if key in seen:
            raise ValueError("normalize before totaling")
        seen.add(key)
        charge = (
            r.get("billed")
            if rates is None
            else scenario(r, rates.get(tuple(r.get("observed") or ())))
        )
        items = [charge, r.get("review"), r.get("tools"), r.get("switch")]
        if any(v is None or not math.isfinite(v) or v < 0 for v in items):
            return None
        cost += sum(items)
    return cost
