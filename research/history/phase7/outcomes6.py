"""Audit objective evidence separately from user ratings. Never learn from a guess."""

import json
import sqlite3
import statistics
from collections import Counter, defaultdict

import verification


def roles(raw):
    try:
        labels = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return None
    if isinstance(labels, list) and all(isinstance(x, str) and x for x in labels):
        return labels
    return None


def agents(row):
    """Match completed native receipts to the role multiset before graph verification."""
    expected = roles(row["planned_roles"])
    counts = [row[k] for k in ("observed", "completed", "failed")]
    if row["failed"]:
        return "incomplete"
    if expected is None or any(type(n) is not int or n < 0 for n in counts):
        return "unknown"
    if row["completed"] != row["observed"]:
        return "incomplete"
    if row["observed"] != len(expected):
        return "mismatch"
    try:
        actual = json.loads(row["observed_roles"])
    except (ValueError, TypeError, RecursionError):
        return "unknown"
    if not isinstance(actual, list) or len(actual) != len(expected):
        return "unknown"
    for child in actual:
        if not isinstance(child, dict) or not all(
            isinstance(child.get(k), str) and child[k]
            for k in ("role", "model", "effort")
        ):
            return "unknown"
        if child.get("status") != "completed":
            return "incomplete"
    return (
        "match"
        if Counter(x["role"] for x in actual) == Counter(expected)
        else "mismatch"
    )


def blocks_delivery(row):
    if row["writable"] and row["state"] != "checked":
        return True
    # Older projections can confirm a solo answer without reporting any child counts.
    # This exception never qualifies the turn for learning or verified outcomes.
    if roles(row["planned_roles"]) == [] and all(
        row[k] is None for k in ("observed_roles", "observed", "completed", "failed")
    ):
        return False
    return agents(row) != "match"


def packages_confirmed(row):
    """Only graph replay checks child identity, assigned model, effort and dependencies."""
    try:
        p = json.loads(row["package_counts"])
        return (
            isinstance(p, dict)
            and p.get("complete") is True
            and all(
                type(p.get(k)) is int for k in ("total", "receipts", "ready", "replans")
            )
            and p["receipts"] == p["total"] > 0
            and p["ready"] == 0
            and p["replans"] == row["reassessments"] >= 0
        )
    except (ValueError, TypeError, RecursionError):
        return False


def _checked_change(db, row):
    """Match the current revision, its graph and a fresh mandatory check receipt."""
    import learning7

    if (
        not packages_confirmed(row)
        or roles(row["planned_roles"]) is None
        or not learning7.change_proof(row)
    ):
        return False
    summary = verification.check_summary(db, row["id"])
    if not summary.get("checks") or not summary.get("mandatory"):
        return False
    # Gate labels alone cannot attest an independent check. A later gate
    # revision invalidates even a previously fetched observation.
    checked = db.execute(
        """SELECT DISTINCT c.tool FROM checks c JOIN turn_evidence e ON c.job=e.job
           WHERE c.job=? AND e.revision=? AND e.checked_at=? AND e.state='checked'
           AND (c.scheduler IS NOT 'gate7' OR c.identity=e.revision)
           AND c.code=0 AND c.reused=0 AND c.required=1 AND c.at BETWEEN ? AND e.checked_at""",
        (row["id"], row["revision_verified"], row["gate_at"], row["created"]),
    )
    tools = {r[0] for r in checked}
    return bool(tools & learning7.suite_tools(row))


def gate_open(db, row):
    """Missing or inconsistent verification blocks promotion and graded learning."""
    try:
        return bool(verification.gate(db, row)) or (
            row["writable"] and not _checked_change(db, row)
        )
    except (ValueError, TypeError, RecursionError, sqlite3.Error):
        return True


def barriers(r):
    missing = []
    if not r["feedback"] or r["quality"] not in ("accepted", "failed", "partial"):
        missing.append("missing_user_grade")
    if (
        not r["measured"]
        or not r["actual"]
        or not r["actual_effort"]
        or r["actual"] != r["selected"]
        or r["actual_effort"] != r["effort"]
        or r["mixed"]
    ):
        missing.append("assignment_unconfirmed")
    if r["status"] != "completed" or r["final_answer"] != 1:
        missing.append("delivery_unconfirmed")
    if r["writable"]:
        if (
            r["state"] != "checked"
            or r["gate_checks"] != "pass"
            or not r["revision_verified"]
            or not r["changed"]
            or r["gate_review"] not in ("na", "pass")
        ):
            missing.append("revision_unconfirmed")
    elif r["state"] != "unchanged" or r["changed"] != 0:
        missing.append("read_only_unconfirmed")
    if r["needs_review"] and r["gate_review"] != "pass":
        missing.append("review_unconfirmed")
    team = agents(r)
    if team != "match":
        missing.append("agents_" + team)
    if not packages_confirmed(r):
        missing.append("packages_unconfirmed")
    if (
        r["routing_error"]
        or r["corrected"]
        or r["regression"]
        or r["quality"] in ("failed", "partial")
        or "fail" in (r["tests"], r["review"])
    ):
        missing.append("negative_evidence")
    if r["reassessments"] is None:
        missing.append("missing_reassessment")
    if r["choice_reason"] == "override" or r["mode"] != "auto":
        missing.append("manual_choice")
    return missing


def first_attempt(db, row, *, gate_checked=False):
    if not gate_checked and gate_open(db, row):
        return False
    summary = verification.check_summary(db, row["id"])
    if row["writable"] and (not summary.get("checks") or not summary.get("mandatory")):
        return False
    return all(
        row[key] == 0
        for key in ("retries", "provider_retries", "escalations", "reassessments")
    ) and not summary.get("failed_attempts")


def audit(db, rows):
    import learning7

    shadow = learning7.Shadow()
    reasons = Counter()
    bands = defaultdict(list)
    totals = Counter()
    for r in rows:
        failures = barriers(r)
        if gate_open(db, r):
            failures.append("gate_open")
        reasons.update(failures)
        totals["observations"] += 1
        totals["corrections"] += bool(r["corrected"] or r["routing_error"])
        totals["retries"] += (r["retries"] or 0) + (r["provider_retries"] or 0)
        totals["escalations"] += r["escalations"] or 0
        totals["agent_mismatches"] += "agents_mismatch" in failures
        first = None
        # A verified change is separate from an explicit user rating.
        if r["writable"] and not (
            set(failures) - {"missing_user_grade", "manual_choice"}
        ):
            totals["verified_changes"] += 1
            if r["gate_review"] == "pass":
                totals["independently_reviewed"] += 1
            first = first_attempt(db, r, gate_checked=True)
            if first:
                totals["verified_first_attempt"] += 1
        shadow.observe(r, failures, first)
        if r["measured"] and r["actual"] and r["actual_effort"] and not r["mixed"]:
            bands[(r["actual"], r["actual_effort"])].append((r, failures))
    rollup = []
    for (model, effort), items in bands.items():
        seconds = [x["elapsed"] for x, _ in items if x["elapsed"] is not None]
        tokens = [
            x["input"] + x["output"]
            for x, _ in items
            if x["input"] is not None and x["output"] is not None
        ]
        rollup.append(
            {
                "model": model,
                "effort": effort,
                "n": len(items),
                "median_seconds": statistics.median(seconds) if seconds else None,
                "median_lead_tokens": statistics.median(tokens) if tokens else None,
                "accepted": sum(
                    not errors and x["quality"] == "accepted" for x, errors in items
                ),
            }
        )
    return {
        "observed": totals,
        "barriers": reasons,
        "models": rollup,
        "shadow7": shadow.report(),
    }
