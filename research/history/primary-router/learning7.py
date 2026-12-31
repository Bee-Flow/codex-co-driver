"""Observational comparisons conditional on delivered, independently checked changes."""

import json
import math
import re
from collections import Counter, defaultdict
from statistics import median
from typing import NamedTuple

import cost7
import history
import routing
import teams
import understanding

VERSION = "checked-7.1"
AXES = ("model", "effort", "helpers", "adviser")
EFFORTS = {"minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"}


def _number(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def _tokens(row):
    # Provider and adviser usage are distinct. Neither includes unreported child usage.
    counts = [row["input"], row["output"]]
    if row["consultation"]:
        counts.extend((row["advisory_input"], row["advisory_output"]))
    return sum(counts) if all(type(x) is int and x >= 0 for x in counts) else None


def _stratum(r):
    # Include the exact available catalogue and strategy revision internally. They
    # are not printed and are never passed to a provider. Compare one axis at a time.
    if not all(
        isinstance(r[k], str)
        for k in ("actual", "actual_effort", "strategy_version", "candidate_set")
    ):
        return None
    import outcomes6

    planned = outcomes6.effective_roles(r)
    if planned is None:
        return None
    version, sep, advisor = (r["strategy_version"] or "").rpartition("-")
    if (
        not sep
        or not version
        or advisor not in (("luna", "terra") if r["consultation"] else ("local",))
        or r["category"] not in understanding.LABELS
        or r["language"] not in (*routing.LANGUAGES, "other")
        or r["project"] not in (*routing.LANGUAGES, "bee-flow", "general", "mixed")
        or r["risk"] not in ("low", "moderate", "high")
        or r["complexity"] not in range(1, 6)
        or r["actual_effort"] not in EFFORTS
        or not re.fullmatch(r"gpt-[a-z0-9.-]{1,48}", r["actual"])
        or not re.fullmatch(r"[a-f0-9]{32}", r["candidate_set"] or "")
        or not all(role in teams.NATIVE for role in planned)
        or len(set(planned)) != len(planned)
        or r["gate_scope"] not in ("focused", "project")
        or r["needs_review"] not in (0, 1)
    ):
        return None
    workload = (
        r["category"],
        r["language"],
        r["project"],
        r["complexity"],
        r["risk"],
        r["gate_scope"],
        r["needs_review"],
    )
    arm = (r["actual"], r["actual_effort"], tuple(sorted(planned)), advisor)
    return (version, r["candidate_set"], workload, arm)


def change_proof(r):
    # Counters must be measured, including zeros. Never infer a successful test
    # from an agent assertion, an empty suite or the absence of an error.
    if (
        r["writable"] != 1
        or r["measured"] != 1
        or r["mixed"] != 0
        or r["phase"] != "delivery"
        or r["needs_review"] not in (0, 1)
        or r["tests"] != "pass"
        or r["gate_exit"] != 0
        or type(r["changed"]) is not int
        or r["changed"] <= 0
        or not isinstance(r["revision_verified"], str)
        or not re.fullmatch(r"[a-f0-9]{24}", r["revision_verified"])
        or json.loads(r["package_counts"]).get("verified_revision")
        != r["revision_verified"]
        or not _number(r["gate_at"])
        or not _number(r["created"])
        or r["gate_at"] < r["created"]
        or any(
            type(r[k]) is not int or r[k] < 0
            for k in (
                "retries",
                "provider_retries",
                "reassessments",
                "escalations",
                "routing_error",
                "corrected",
                "regression",
            )
        )
    ):
        return False
    import outcomes6

    reviewer = "reviewer" in (outcomes6.effective_roles(r) or ())
    if (
        r["needs_review"]
        or history.requires_review(r)
        or reviewer
        or r["gate_review"] == "pass"
    ) and not (reviewer and r["gate_review"] == "pass" and r["review"] == "pass"):
        return False
    return bool(suite_tools(r))


def suite_tools(r):
    import static8

    try:
        labels = json.loads(r["gate_commands"])
    except (ValueError, TypeError, RecursionError):
        return set()
    tools = set()
    if isinstance(labels, list):
        for label in labels:
            if not isinstance(label, str):
                continue
            if label == static8.LABEL:
                tools.add(static8.VERSION)
            elif label == "Python assertion suite":
                tools.update(("python", "Pytest"))
            elif label.startswith("go test "):
                tools.add("go test")
            elif label.startswith("bf-check "):
                tools.add("bf-check")
    return tools


class Entry(NamedTuple):
    status: str
    first: bool
    credits: float | None
    seconds: float | None
    tokens: int | None
    correction: bool = False
    input_tokens: int | None = None
    cached: int | None = None
    cache_savings: float | None = None
    all_tokens: int | None = None
    rework: bool | None = None


def _credit(row):
    """Opaque or incomplete ledgers cannot establish weighted cost."""
    cost = row.get("ledger7") if isinstance(row, dict) else None
    if not isinstance(cost, dict) or cost.get("complete") is not True:
        return None
    roles, overheads = cost.get("by_role"), cost.get("overheads")
    if (
        not isinstance(roles, dict)
        or not isinstance(overheads, dict)
        or not _number(cost.get("credits"))
        or any(
            type(cost.get(k)) is not int or cost[k] < 0
            for k in ("input", "cached", "output", "total")
        )
        or cost["cached"] > cost["input"]
        or cost["total"] != cost["input"] + cost["output"]
        or any(
            type(row[k]) is not int or row[k] < 0
            for k in ("observed", "retries", "provider_retries", "escalations")
        )
        or row["consultation"] not in (0, 1)
        or cost.get("versions") != [cost7.CAT["version"]]
        or type(cost.get("retry_calls")) is not int
        or cost["retry_calls"] < row["provider_retries"] + row["retries"]
        or type(cost.get("helpers")) is not int
        or cost["helpers"] < row["observed"]
        or row["consultation"] != int("adviser" in roles)
        or row["mixed"] != 0
        or row["measured"] != 1
        or row["actual"] not in (cost.get("by_model") or {})
        or not isinstance(cost.get("lead_models"), dict)
        or set(cost["lead_models"]) != {row["actual"]}
        or cost["lead_models"][row["actual"]] != roles.get("lead")
    ):
        return None
    needed = {"lead"}
    if row["consultation"] == 1:
        if not _number(overheads.get("adviser")):
            return None
        needed.add("adviser")
    if row["observed"]:
        if not _number(overheads.get("helpers")):
            return None
        try:
            actual = json.loads(row["observed_roles"])
            if not isinstance(actual, list) or len(actual) != row["observed"]:
                return None
            for child in actual:
                if child["role"] not in teams.NATIVE:
                    return None
                needed.add(child["role"])
        except (ValueError, TypeError, KeyError, RecursionError):
            return None
    if "reviewer" in needed and not _number(overheads.get("review")):
        return None
    if (row["provider_retries"] or row["retries"]) and not _number(
        overheads.get("retry")
    ):
        return None
    if any(
        not isinstance(roles.get(k), dict) or not _number(roles[k].get("credits"))
        for k in needed
    ):
        return None
    return cost["credits"]


def _entry(row, verified, first):
    if (
        row["status"] == "failed"
        or row["quality"] == "failed"
        or row["regression"]
        or "fail"
        in (row["tests"], row["review"], row["gate_checks"], row["gate_review"])
    ):
        status = "failed"
    elif row["corrected"] or row["routing_error"] or row["quality"] == "partial":
        status = "corrected_or_partial"
    elif verified:
        status = "verified"
    else:
        status = "unknown"
    elapsed = row["elapsed"] if _number(row["elapsed"]) else None
    ledger = row.get("ledger7") if isinstance(row, dict) else None
    ledger = ledger if isinstance(ledger, dict) else {}
    credits = _credit(row)
    priced = credits is not None
    return Entry(
        status,
        status == "verified" and bool(first) and not ledger.get("retry_calls"),
        credits,
        None if ledger.get("retry_calls") else elapsed,
        None if ledger.get("retry_calls") else _tokens(row),
        bool(row["routing_error"] or row["corrected"]),
        ledger["input"] if priced else None,
        ledger["cached"] if priced else None,
        ledger["cache_savings"]
        if priced and _number(ledger.get("cache_savings"))
        else None,
        ledger["total"] if priced else None,
        bool(
            ledger.get("retry_calls")
            or row["retries"]
            or row["provider_retries"]
            or row["corrected"]
        )
        if priced
        else None,
    )


def _coverage(row):
    known = row["measured"] == 1 and row["mixed"] == 0
    model = row["actual"]
    yield (
        "model",
        model
        if known
        and isinstance(model, str)
        and re.fullmatch(r"gpt-[a-z0-9.-]{1,48}", model)
        else "unknown",
    )
    yield (
        "effort",
        row["actual_effort"]
        if known and row["actual_effort"] in EFFORTS
        else "unknown",
    )
    yield (
        "project",
        row["project"]
        if row["project"] in (*routing.LANGUAGES, "bee-flow", "mixed", "general")
        else "unknown",
    )
    yield (
        "task",
        row["category"] if row["category"] in understanding.LABELS else "unknown",
    )
    helpers = "unknown"
    try:
        children = json.loads(row["observed_roles"])
        if (
            isinstance(children, list)
            and len(children) == row["observed"]
            and all(
                isinstance(child, dict) and child.get("role") in teams.NATIVE
                for child in children
            )
        ):
            helpers = "+".join(sorted(child["role"] for child in children)) or "solo"
    except (ValueError, TypeError, RecursionError):
        pass
    yield "agents", helpers


def _summary(rows):
    n = len(rows)
    counts = Counter(r.status for r in rows)
    first = sum(r.first for r in rows)
    verified = counts["verified"]
    credits = [r.credits for r in rows if r.credits is not None]
    seconds = [r.seconds for r in rows if r.seconds is not None]
    known = [r for r in rows if r.input_tokens is not None and r.cached is not None]
    inputs = sum(r.input_tokens for r in known)
    cached = sum(r.cached for r in known)
    savings = [r.cache_savings for r in rows if r.cache_savings is not None]
    return {
        "n": n,
        "verified": verified,
        "first": first,
        "failed": counts["failed"],
        "corrected_or_partial": counts["corrected_or_partial"],
        "corrections_including_failures": sum(r.correction for r in rows),
        "unknown": counts["unknown"],
        "priced": len(credits),
        "timed": len(seconds),
        "cache_observations": len(known),
        "measured_cached": cached if known else None,
        "measured_uncached": inputs - cached if known else None,
        "measured_cache_ratio": cached / inputs if inputs else None,
        "cache_savings_credits": math.fsum(savings)
        if n and len(savings) == n
        else None,
        "verified_interval99": history.wilson(verified, n) if n else None,
        "first_interval99": history.wilson(first, n) if n else None,
        "measured_credits": math.fsum(credits) if credits else None,
        "verified_rate": verified / n if n else None,
        "first_rate": first / n if n else None,
        "recorded_correction_rate": sum(r.correction for r in rows) / n if n else None,
        "rework_rate": sum(bool(r.rework) for r in rows) / n
        if n and all(r.rework is not None for r in rows)
        else None,
        "tokens_per_verified": sum(
            r.all_tokens for r in rows if r.all_tokens is not None
        )
        / verified
        if verified and all(r.all_tokens is not None for r in rows)
        else None,
        "credits_per_first_pass": math.fsum(credits) / first
        if first and len(credits) == n
        else None,
        "verified_per_credit": verified / math.fsum(credits)
        if len(credits) == n and math.fsum(credits) > 0
        else None,
        "credits_per_verified": math.fsum(credits) / verified
        if verified and len(credits) == n
        else None,
        "provider_seconds_per_verified": math.fsum(seconds) / verified
        if verified and len(seconds) == n
        else None,
    }


def _median_bounds(values):
    # Distribution-free order statistic bounds via a two-sided Hoeffding tail.
    ordered = sorted(values)
    n = len(ordered)
    lo = math.floor(n / 2 - math.sqrt(n * math.log(200) / 2)) - 1
    if lo < 0:
        return -math.inf, math.inf
    return ordered[lo], ordered[-lo - 1]


def _prefer(left, right):
    """Lexicographic protection, with no economic judgement on partial ledgers."""
    x, y = _summary(left), _summary(right)
    if x["unknown"] or y["unknown"]:
        return None
    for target in ("verified", "first"):
        if x[target] * y["n"] < y[target] * x["n"]:
            return None
    for target in ("verified", "first"):
        if x[target] * y["n"] != y[target] * x["n"]:
            return (
                target
                if x[target + "_interval99"][0] > y[target + "_interval99"][1]
                else None
            )
    # Compare only when recorded success and first-pass rates match. Require
    # directionally consistent means and clearly separated median bounds.
    for field, ratio in (
        ("credits", "credits_per_verified"),
        ("seconds", "provider_seconds_per_verified"),
    ):
        if x[ratio] is None or y[ratio] is None:
            return None
        if x[ratio] != y[ratio]:
            if (
                x[ratio] < y[ratio]
                and _median_bounds([getattr(r, field) for r in left])[1]
                < _median_bounds([getattr(r, field) for r in right])[0]
            ):
                return field
            return None
    return None


def _compare(groups):
    comparisons = defaultdict(dict)
    for (version, catalog, workload, arm), rows in groups.items():
        for i, axis in enumerate(AXES):
            key = (version, catalog, workload, axis, arm[:i] + arm[i + 1 :])
            comparisons[key][arm[i]] = rows
    proposals, pareto = [], []
    for (_, _, workload, axis, fixed), arms in comparisons.items():
        if len(arms) < 2 or any(
            sum(r.status == "verified" for r in rows) < 60 for rows in arms.values()
        ):
            continue
        base = {"workload": workload, "axis": axis, "fixed": fixed}
        for arm, rows in arms.items():
            support = set()
            for other, control in arms.items():
                if arm == other:
                    continue
                # Input order is newest first. Historical ranking and confirmation
                # independently require the same protected comparison to hold.
                support.add(_prefer(rows[30:], control[30:]))
                support.add(_prefer(rows[:30], control[:30]))
            if len(support) == 1 and None not in support:
                proposals.append(dict(base, arm=arm, criterion=support.pop()))
        points = {}
        for arm, rows in arms.items():
            summary = _summary(rows)
            cost = summary["credits_per_verified"]
            seconds = summary["provider_seconds_per_verified"]
            if summary["unknown"] or cost is None or seconds is None:
                break
            points[arm] = (
                summary["verified"] / summary["n"],
                summary["first"] / summary["n"],
                -cost,
                -seconds,
            )
        else:
            frontier = [
                arm
                for arm, p in points.items()
                if not any(
                    other != p and all(v >= u for u, v in zip(p, other))
                    for other in points.values()
                )
            ]
            pareto.append(dict(base, arms=frontier))
    return proposals, pareto


class Shadow:
    """Feed latest records first. A correction invalidates the old thread sample."""

    def __init__(self):
        self.seen = set()
        self.rejections = Counter()
        self.groups = defaultdict(list)
        self.coverage = defaultdict(list)
        self.all = []

    def observe(self, r, failures, first):
        keys = {(k, r[k]) for k in ("thread", "session") if r[k]}
        duplicate = self.seen.intersection(keys)
        self.seen.update(keys)
        bound = bool(r["thread"] and r["session"] and r["turn"])
        clean = not (set(failures) - {"missing_user_grade", "manual_choice"})
        verified = bound and clean and first is not None and change_proof(r)
        item = _entry(r, verified, first)
        self.all.append(item)
        for key in _coverage(r):
            self.coverage[key].append(item)
        if not bound or duplicate:
            self.rejections["unbound_or_superseded"] += 1
        elif (
            r["consultation"] not in (0, 1)
            or r["mode"] != "auto"
            or r["choice_reason"] not in ("prior", "history", "semantic")
        ):
            self.rejections["uncontrolled_choice"] += 1
        elif (
            (key := _stratum(r)) is None
            or not _number(r["created"])
            or r["writable"] != 1
        ):
            self.rejections["incomparable"] += 1
        else:
            self.groups[key].append(item)
            if not verified:
                self.rejections[
                    "blocked_evidence" if not clean else "no_independent_change_proof"
                ] += 1

    def report(self):
        cohorts = []
        eligible = 0
        for (_, _, workload, arm), rows in self.groups.items():
            summary = _summary(rows)
            eligible += summary["verified"]
            if len(rows) < 30:
                continue
            seconds = [r.seconds for r in rows]
            tokens = [r.tokens for r in rows]
            cohorts.append(
                dict(
                    summary,
                    workload=workload,
                    arm=dict(zip(AXES, arm)),
                    first_without_recorded_retry=summary["first"],
                    interval99=summary["first_interval99"],
                    median_provider_seconds=median(seconds)
                    if None not in seconds
                    else None,
                    median_lead_plus_adviser_tokens=median(tokens)
                    if None not in tokens
                    else None,
                )
            )
        proposals, pareto = _compare(self.groups)
        return {
            "version": VERSION,
            "policy": "shadow",
            "eligible": eligible,
            "excluded": dict(self.rejections),
            "cohorts": cohorts,
            "proposals": proposals,
            "pareto": pareto,
            "conservation": _summary(self.all),
            "coverage": [
                dict(_summary(rows), axis=axis, group=group)
                for (axis, group), rows in self.coverage.items()
            ],
        }
