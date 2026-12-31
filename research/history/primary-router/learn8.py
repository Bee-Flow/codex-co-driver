"""Offline, disposable forecasts. No route changes, persistence or provider access."""

import json
import math
from collections import Counter, defaultdict
from copy import deepcopy
from statistics import median

import cost7
import history
import learning7
import outcomes6
import registry
import routing
import teams
import understanding

VERSION = "matched-8a.3"
STRATEGY = "8a.1"
MIN_SLICE = 30
MIN_SUCCESS = 60
OUTCOMES = (
    "verified_success",
    "partial_success",
    "failed",
    "unverified",
    "blocked",
    "cancelled",
)
AXES = ("model", "effort", "team", "consultation")
TOOLS = {r["name"] for r in registry.CATALOG} | {"python", "bf-check"}
COUNTERS = ("retries", "provider_retries", "escalations")
VOCAB = {
    "actual": cost7.CAT["models"],
    "actual_effort": learning7.EFFORTS,
    "category": understanding.LABELS,
    "language": (*routing.LANGUAGES, "other"),
    "project": (*routing.LANGUAGES, "general", "mixed", "bee-flow"),
    "risk": ("low", "moderate", "high"),
    "scope": ("focused", "project"),
}


def _integer(x, limit=10**16):
    return type(x) is int and 0 <= x <= limit


def _number(x):
    return type(x) in (float, int) and 0 <= x <= 10**16


def _text(x):
    return type(x) is str and 0 < len(x) <= 256 and bool(x.strip())


def _label(x, choices):
    return x if _text(x) and x in choices else "unknown"


def _roles(r):
    roles = r.get("roles")
    if (
        isinstance(roles, tuple)
        and len(roles) <= len(teams.NATIVE)
        and all(_text(x) and x in teams.NATIVE for x in roles)
        and len(set(roles)) == len(roles)
    ):
        return tuple(sorted(roles))
    return None


def _plan(r):
    labels = outcomes6.roles(r.get("planned_roles"))
    if labels is not None and _roles({"roles": tuple(labels)}) is not None:
        return tuple(labels)
    return None


def _configuration(r):
    required = ("planned_roles", "observed_roles", "observed", "completed", "failed")
    if not all(k in r for k in required) or outcomes6.agents(r) != "match":
        return None
    children = json.loads(r["observed_roles"])
    if any(
        c["model"] not in VOCAB["actual"] or c["effort"] not in learning7.EFFORTS
        for c in children
    ):
        return None
    config = tuple(sorted((c["role"], c["model"], c["effort"]) for c in children))
    if tuple(x[0] for x in config) != _roles(r):
        return None
    return config


def _affinity(r):
    ledger = r.get("ledger")
    return _label(
        ledger.get("affinity") if isinstance(ledger, dict) else r.get("affinity"),
        ("stay", "switch", "first_run"),
    )


def _key(r):
    """Only fields available before the attempt belong in the forecast key."""
    features = tuple(_label(r.get(k), v) for k, v in VOCAB.items())
    roles = _plan(r)
    if not _text(r.get("strategy_version")):
        return None
    revision, _, adviser = r["strategy_version"].rpartition("-")
    if (
        not revision
        or adviser not in (("luna", "terra") if r.get("consultation") else ("local",))
        or "unknown" in features
        or r.get("strategy") != STRATEGY
        or not _text(r.get("candidate_set"))
        or not _integer(r.get("complexity"), 5)
        or not r["complexity"]
        or not _integer(r.get("slots"), 4)
        or not r["slots"]
        or not _integer(r.get("consultation"), 1)
        or type(r.get("review")) is not bool
        or roles is None
        or (r["review"] and "reviewer" not in roles)
    ):
        return None
    workload = (
        (STRATEGY, revision),
        r["candidate_set"],
        *features[2:],
        r["complexity"],
        r["review"],
        bool(r["writable"]) if r.get("writable") in (0, 1) else None,
        _affinity(r),
    )
    arm = (*features[:2], (roles, r["slots"]), adviser)
    return workload, arm


def _valid_totals(part):
    if not isinstance(part, dict) or not all(
        _integer(part.get(k))
        for k in ("calls", "input", "output", "cached", "uncached", "total")
    ):
        return False
    return bool(
        part["calls"]
        and part["input"] == part["cached"] + part["uncached"]
        and part["total"] == part["input"] + part["output"]
        and (part["input"] == 0 or _number(part.get("cache_ratio")))
        and part.get("cache_ratio") == _ratio(part["cached"], part["input"])
        and _number(part.get("credits"))
        and _number(part.get("cache_savings"))
        and bool(part["cache_savings"]) == bool(part["cached"])
        and (
            part.get("reasoning") is None or _integer(part["reasoning"], part["output"])
        )
    )


def _reconciles(total, parts):
    return all(
        sum(part[k] for part in parts) == total[k]
        for k in ("calls", "input", "cached", "output")
    ) and all(
        math.isclose(math.fsum(part[k] for part in parts), total[k], rel_tol=1e-12)
        for k in ("credits", "cache_savings")
    )


def _possible_charge(model, totals):
    # The grouped ledger omits tier and date. Require a consistent known
    # multiplier for one call, and tariff bounds when several tiers may mix.
    card = cost7.CAT
    x, y, z, fast, ultra = card["models"][model]
    base = (
        float(x * totals["uncached"] + y * totals["cached"] + z * totals["output"])
        / 1e6
    )
    saved = float((x - y) * totals["cached"]) / 1e6
    multipliers = {1}
    if fast:
        multipliers.add(card["fast_credits"])
    if ultra:
        multipliers.add(card["ultrafast_credits"])
        promo = card["ultrafast_purchased_promo"]
        if model in promo["models"]:
            multipliers.add(promo["credits"])
    pairs = ((base, totals["credits"]), (saved, totals["cache_savings"]))
    if totals["calls"] == 1:
        return any(
            all(math.isclose(a * m, b, rel_tol=1e-12, abs_tol=1e-12) for a, b in pairs)
            for m in multipliers
        )
    return all(
        a * (1 - 1e-12) <= b <= a * max(multipliers) * (1 + 1e-12) for a, b in pairs
    )


def _bound_models(s):
    """Check role-to-model assignments against independent grouped call counters."""
    ledger, r = s["ledger"], s["row"]
    assigned = {"lead": r["actual"]}
    assigned.update({name: model for name, model, _ in s["config"]})
    if r["consultation"]:
        assigned["adviser"] = (
            "gpt-6.1-terra"
            if r["strategy_version"].endswith("-terra")
            else "gpt-6-luna"
        )
    models = defaultdict(list)
    for role, model in assigned.items():
        models[model].append(ledger["by_role"][role])
    return models.keys() == ledger["by_model"].keys() and all(
        _reconciles(ledger["by_model"][model], parts) for model, parts in models.items()
    )


def _ledger(r):
    """Require current, reconciled, fully covered role costs, including retries."""
    ledger, roles = r.get("ledger"), _roles(r)
    if (
        not isinstance(ledger, dict)
        or roles is None
        or r.get("observed") != len(roles)
        or not _integer(r.get("consultation"), 1)
        or not all(_integer(r.get(k)) for k in COUNTERS)
        or not _text(r.get("actual"))
        or not isinstance(ledger.get("by_model"), dict)
        or not isinstance(ledger.get("by_role"), dict)
        or not isinstance(ledger.get("overheads"), dict)
        or any(
            not _number(ledger["overheads"].get(k))
            for k in ("helpers", "adviser", "review", "retry")
        )
        or not _integer(ledger.get("retry_calls"))
        or not _integer(ledger.get("helpers"))
        or not _valid_totals(ledger)
    ):
        return None
    by_role = ledger["by_role"]
    expected = {"lead", *roles}
    if r["consultation"]:
        expected.add("adviser")
    if (
        set(by_role) != expected
        or not ledger["by_model"].keys() <= cost7.CAT["models"].keys()
    ):
        return None
    for parts in (by_role.values(), ledger["by_model"].values()):
        if not all(map(_valid_totals, parts)) or not _reconciles(ledger, parts):
            return None
    if any(
        not _possible_charge(model, part) for model, part in ledger["by_model"].items()
    ):
        return None
    overhead = ledger["overheads"]
    if (
        sum(by_role[k]["calls"] for k in roles) != ledger["helpers"]
        or ledger["retry_calls"] >= ledger["calls"]
        or overhead["retry"] > ledger["credits"]
        or (not ledger["retry_calls"] and overhead["retry"] != 0)
        or overhead["adviser"] != by_role.get("adviser", {}).get("credits", 0)
        or overhead["review"] != by_role.get("reviewer", {}).get("credits", 0)
        or not math.isclose(
            overhead["helpers"],
            math.fsum(by_role[k]["credits"] for k in roles),
            rel_tol=1e-12,
        )
    ):
        return None
    # Reuse the phase 7 lead, rate card, helper and retry coverage checks.
    row = {k: r[k] for k in (*COUNTERS, "actual", "consultation")}
    row.update(
        ledger7=ledger,
        observed=r.get("observed"),
        observed_roles=r.get("observed_roles"),
        mixed=r.get("mixed", 0),
        measured=r.get("measured", 1),
    )
    if learning7._credit(row) is None:
        return None
    return ledger


def _sample(r):
    ledger = _ledger(r)
    status = r.get("status")
    if status not in OUTCOMES:
        status = "unverified"
    if status == "verified_success" and (
        r.get("regression") or r.get("violation") is True or r.get("tests") == "fail"
    ):
        status = "failed"
    elif status == "verified_success" and r.get("corrected"):
        status = "partial_success"
    first = r.get("first")
    if status in ("failed", "partial_success", "cancelled", "blocked"):
        first = False
    elif status != "verified_success" or type(first) is not bool:
        first = None
    elif (ledger and ledger["retry_calls"]) or any(r.get(k) for k in COUNTERS):
        first = False
    elif not all(_integer(r.get(k)) for k in COUNTERS):
        first = None
    elapsed = r.get("elapsed")
    seconds = (
        elapsed
        if _number(elapsed)
        and r.get("provider_retries") == 0
        and not (ledger and ledger["retry_calls"])
        else None
    )
    return {
        "row": r,
        "config": _configuration(r),
        "ledger": ledger,
        "status": status,
        "first": first,
        "seconds": seconds,
    }


def _ratio(x, n):
    return x / n if n else None


def _totals(group):
    n = len(group)
    counts = Counter(s["status"] for s in group)
    verified = counts["verified_success"]
    first = sum(s["first"] is True for s in group)
    first_known = sum(s["first"] is not None for s in group)
    ledgers = [s["ledger"] for s in group if s["ledger"]]
    seconds = [s["seconds"] for s in group if s["seconds"] is not None]
    priced = len(ledgers)
    credits = math.fsum(l["credits"] for l in ledgers)
    inputs = sum(l["input"] for l in ledgers)
    cached = sum(l["cached"] for l in ledgers)
    full = n and priced == n
    return {
        "n": n,
        "outcomes": {k: counts[k] for k in OUTCOMES},
        "verified": verified,
        "verified_rate": _ratio(verified, n),
        "verified_interval99": history.wilson(verified, n) if n else None,
        "first": first,
        "first_known": first_known,
        "first_rate": _ratio(first, n) if first_known == n else None,
        "timed": len(seconds),
        "priced": priced,
        "measured_credits": credits if priced else None,
        "credits_per_verified": _ratio(credits, verified) if full else None,
        "credits_per_first_pass": _ratio(credits, first)
        if full and first_known == n
        else None,
        "verified_per_credit": _ratio(verified, credits) if full else None,
        "lead_seconds_per_verified": _ratio(math.fsum(seconds), verified)
        if len(seconds) == n
        else None,
        "tokens_per_verified": _ratio(sum(l["total"] for l in ledgers), verified)
        if full
        else None,
        "measured_cached": cached if priced else None,
        "measured_uncached": inputs - cached if priced else None,
        "measured_cache_ratio": _ratio(cached, inputs),
        "cache_savings_credits": math.fsum(l["cache_savings"] for l in ledgers)
        if full and all(_number(l.get("cache_savings")) for l in ledgers)
        else None,
    }


def _signals(samples):
    rows = [s["row"] for s in samples]
    out = {}
    for k in ("corrected", "regression", "claimed", "violation", "rework", *COUNTERS):
        vals = [r.get(k) for r in rows]
        known = [v for v in vals if _integer(v) or type(v) is bool]
        count = sum(bool(v) for v in known)
        out[k] = {
            "known": len(known),
            "positive": count,
            "unknown": len(rows) - len(known),
            "rate": _ratio(count, len(rows)) if len(known) == len(rows) else None,
        }
    tests = Counter(_label(r.get("tests"), ("pass", "fail")) for r in rows)
    out["tests"] = {k: tests[k] for k in ("pass", "fail", "unknown")}
    claims = Counter(s["status"] for s in samples if s["row"].get("claimed") is True)
    out["claimed_by_status"] = {k: claims[k] for k in OUTCOMES}
    context = [
        r["context"] for r in rows if _number(r.get("context")) and r["context"] <= 100
    ]
    out["context"] = {
        "known": len(context),
        "median_percent": median(context) if context else None,
    }
    return out


def _coverage(samples):
    groups = defaultdict(list)
    for s in samples:
        r = s["row"]
        for k, choices in VOCAB.items():
            groups[k, _label(r.get(k), choices)].append(s)
        for k, limit in (("complexity", 5), ("slots", 4), ("consultation", 2)):
            value = r.get(k)
            groups[k, value if _integer(value, limit) else "unknown"].append(s)
        groups["affinity", _affinity(r)].append(s)
        groups[
            "review_required",
            r["review"] if type(r.get("review")) is bool else "unknown",
        ].append(s)
        roles = _roles(r)
        groups[
            "team", ("+".join(roles) or "solo") if roles is not None else "unknown"
        ].append(s)
        plan = _plan(r)
        groups[
            "planned_team",
            ("+".join(plan) or "solo") if plan is not None else "unknown",
        ].append(s)
        for name in roles or ():
            groups["helper", name].append(s)
        tools = r.get("tools")
        if isinstance(tools, tuple):
            for name in sorted({_label(k, TOOLS) for k in tools}):
                groups["tool", name].append(s)
    return [dict(axis=k, group=v, **_totals(rows)) for (k, v), rows in groups.items()]


def _role_costs(samples):
    parts = defaultdict(list)
    for s in samples:
        if s["ledger"]:
            for name, part in s["ledger"]["by_role"].items():
                parts[name].append(part)
    return {
        name: {
            "priced_jobs": len(rows),
            "calls": sum(p["calls"] for p in rows),
            "measured_credits": math.fsum(p["credits"] for p in rows),
            "cached": sum(p["cached"] for p in rows),
            "uncached": sum(p["input"] - p["cached"] for p in rows),
            "output": sum(p["output"] for p in rows),
        }
        for name, rows in parts.items()
    }


def _barrier(s):
    r = s["row"]
    if r.get("eligible") is not True:
        return "unbound"
    if (
        r.get("violation") is not False
        or r.get("corrected") != 0
        or r.get("regression") != 0
    ):
        return "adverse_or_unknown"
    if (
        s["status"] not in ("verified_success", "failed", "partial_success")
        or s["first"] is None
    ):
        return "unresolved"
    if not s["ledger"]:
        return "unpriced"
    if s["config"] is None or not _bound_models(s):
        return "missing_or_mismatched_receipt"
    if _affinity(r) == "unknown":
        return "missing_affinity"
    if s["seconds"] is None:
        return "untimed"
    return None


def _point(rows):
    n = len(rows)
    return (
        sum(s["status"] == "verified_success" for s in rows) / n,
        math.fsum(s["ledger"]["credits"] for s in rows) / n,
    )


def _errors(rows, point):
    p, credits = point
    return (
        math.fsum((p - (s["status"] == "verified_success")) ** 2 for s in rows),
        math.fsum(abs(credits - s["ledger"]["credits"]) for s in rows),
    )


def _drift(old, new):
    # Practical abstention limits. These are not statistical equivalence tests.
    for field in ("verified_rate", "first_rate", "measured_cache_ratio"):
        a, b = old[field], new[field]
        if (
            a is None
            or b is None
            or abs(a - b) > (0.20 if field == "measured_cache_ratio" else 0.10)
        ):
            return True
    for field in ("credits_per_verified", "lead_seconds_per_verified"):
        a, b = old[field], new[field]
        if not a or not b or abs(b / a - 1) > 0.25:
            return True
    return False


def _entry(s):
    return learning7.Entry(
        "verified" if s["status"] == "verified_success" else "failed",
        s["first"],
        s["ledger"]["credits"],
        s["seconds"],
        s["ledger"]["total"],
    )


def _winner(left, right):
    def assignments(group):
        return {name: (model, effort) for name, model, effort in group[0][0]["config"]}

    x_config, y_config = assignments(left), assignments(right)
    if any(x_config[k] != y_config[k] for k in x_config.keys() & y_config.keys()):
        return None
    criteria = set()
    for a, b in zip(left, right):
        x, y = _totals(a), _totals(b)
        if x["lead_seconds_per_verified"] > y["lead_seconds_per_verified"]:
            return None
        criteria.add(learning7._prefer(list(map(_entry, a)), list(map(_entry, b))))
    return criteria.pop() if len(criteria) == 1 else None


def _proposals(groups, accepted):
    comparisons = defaultdict(dict)
    for key in groups:
        workload, arm = key
        for i, axis in enumerate(AXES):
            comparisons[workload, axis, arm[:i] + arm[i + 1 :]][arm[i]] = key
    out = []
    for (_, axis, _), arms in comparisons.items():
        if len(arms) < 2 or not all(k in accepted for k in arms.values()):
            continue
        for choice, k in arms.items():
            criteria = {_winner(groups[k], groups[j]) for j in arms.values() if k != j}
            if len(criteria) == 1 and None not in criteria:
                out.append(
                    {
                        "axis": axis,
                        "preferred": choice,
                        "criterion": criteria.pop(),
                        "task": k[0][2],
                        "affinity": k[0][-1],
                        "support": accepted[k],
                        "controls": [
                            {"choice": alt, "support": accepted[other]}
                            for alt, other in arms.items()
                            if other != k
                        ],
                    }
                )
    return out


class Snapshot:
    """Replace from current evidence after any update. Never update incrementally."""

    version = VERSION

    def __init__(self, rows):
        samples = [_sample(r) for r in rows]
        self._points = {}
        self._configs = {}
        self.report = {
            "version": VERSION,
            "policy": "shadow",
            "automatic_promotion": False,
            "conservation": _totals(samples),
            "signals": _signals(samples),
            "coverage": _coverage(samples),
            "roles": _role_costs(samples),
            "unknown": [
                "causal_role_effect",
                "routing_accuracy",
                "false_completion_rate",
                "transfer_tokens",
                "avoided_duplicate_context",
                "subscription_usage",
                "user_satisfaction",
                "wall_time",
                "queue_wait",
                "review_quality",
            ],
        }
        self._evaluate(samples)

    def _evaluate(self, samples):
        excluded = Counter()
        # Do not let a later success erase earlier work. Keep all attempts,
        # veto every affected arm and never treat repeat jobs as independent.
        identities = Counter(
            (k, s["row"][k])
            for s in samples
            for k in ("job", "thread", "contract")
            if _text(s["row"].get(k))
        )
        unresolved = set()
        groups = defaultdict(lambda: ([], []))
        training = []
        split = len(samples) // 2
        for i, s in enumerate(samples):
            r = s["row"]
            ids = {(k, r[k]) for k in ("job", "thread", "contract") if _text(r.get(k))}
            key = _key(r)
            if (key is None or s["config"] is None) and _text(r.get("candidate_set")):
                unresolved.add(
                    (
                        r["candidate_set"],
                        _label(r.get("category"), understanding.LABELS),
                    )
                )
            if key is None:
                excluded["incomparable"] += 1
                continue
            # A missing check must veto the arm, even if other rows look excellent.
            groups[key][int(i < split)].append(s)
            reason = _barrier(s) if len(ids) == 3 else "missing_identity"
            if any(identities[key_id] > 1 for key_id in ids):
                reason = "dependent_attempt"
            if reason:
                excluded[reason] += 1
            elif i >= split:
                training.append(s)
            s["barrier"] = reason
        baseline = _point(training) if training else None
        losses = {name: [0.0, 0.0] for name in ("pooled", "matched", "shrunk")}
        reasons = Counter()
        scored = 0
        # A missing ledger can also erase the pre-turn transition. Without it
        # we cannot safely assign it to stay, switch or the first projected run.
        ambiguous = {(work[:-1], arm) for work, arm in groups if work[-1] == "unknown"}
        for key, (old, new) in groups.items():
            if len(samples) > history.MAX_ROWS:
                reasons["size_limit"] += 1
                continue
            if key[0][1:3] in unresolved:
                reasons["unresolved_assignment"] += 1
                continue
            if (key[0][:-1], key[1]) in ambiguous or any(
                s["barrier"] for s in old + new
            ):
                reasons["missing_or_adverse"] += 1
                continue
            if len({s["config"] for s in old + new}) != 1:
                reasons["mixed_helper_configuration"] += 1
                continue
            if min(len(old), len(new)) < MIN_SLICE or baseline is None:
                reasons["sparse"] += 1
                continue
            exact = _point(old)
            shrunk = tuple(
                (len(old) * a + MIN_SLICE * b) / (len(old) + MIN_SLICE)
                for a, b in zip(exact, baseline)
            )
            scores = {
                name: _errors(new, point)
                for name, point in zip(losses, (baseline, exact, shrunk))
            }
            for name, error in scores.items():
                for j, v in enumerate(error):
                    losses[name][j] += v
            scored += len(new)
            history_stats, recent = _totals(old), _totals(new)
            if _drift(history_stats, recent):
                reasons["drift"] += 1
            elif history_stats["verified"] + recent["verified"] < MIN_SUCCESS:
                reasons["few_verified"] += 1
            elif any(
                x > y + 1e-12 for x, y in zip(scores["matched"], scores["pooled"])
            ):
                reasons["baseline_better"] += 1
            else:
                self._points[key] = _totals(old + new)
                self._configs[key] = old[0]["config"]
        self.report.update(
            eligibility={
                "eligible": len(samples) - sum(excluded.values()),
                "excluded": dict(excluded),
            },
            prediction={
                "train": len(training),
                "holdout": split,
                "scored": scored,
                "arms": len(groups),
                "ready": len(self._points),
                "abstentions": dict(reasons),
                "methods": {
                    k: {"brier": _ratio(b, scored), "credit_mae": _ratio(c, scored)}
                    for k, (b, c) in losses.items()
                },
            },
            proposals=deepcopy(_proposals(groups, self._points)),
        )

    def lookup(self, query):
        """An unseen workload, strategy, arm or cache relation returns no forecast."""
        key = _key(query)
        if key is None or self._configs.get(key) != query.get("helper_config", ()):
            return None
        if "roles" in query and _roles(query) != tuple(sorted(key[1][2][0])):
            return None
        return deepcopy(self._points.get(key))


def fit(rows):
    return Snapshot(rows)


def report(rows):
    return fit(rows).report
