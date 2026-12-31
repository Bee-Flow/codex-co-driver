"""Validate structured evidence while discarding arbitrary model-generated strings."""

import json

import history
import verification

SIGNALS = (
    "done",
    "blocked",
    "needs_input",
    "failed",
    "regression",
    "scope",
    "complexity",
    "contracts",
    "inefficient",
    "finding",
)


def evidence(db, job, payload, available_tools):
    if not isinstance(payload, dict):
        raise TypeError("Expected a structured T3 response")
    signal = payload.get("signal")
    if signal not in SIGNALS:
        raise RuntimeError(
            "T3 returned no recognized completion signal. Inspect the original thread."
        )
    row = history.get(db, job)
    tests, review = payload.get("tests", "unknown"), payload.get("review", "unknown")
    if tests not in history.EVIDENCE or review not in history.EVIDENCE:
        raise ValueError("Invalid evidence labels")
    # The structured answer can be generated before the final Stop hook.
    proof = verification.report(db, job)
    if proof:
        if proof["checks"] == "fail":
            tests = "fail"
        if proof["review"] == "missing" and review != "fail":
            review = "unknown"
        if proof["state"] == "checked":
            if tests != "fail" and proof["checks"] == "pass":
                tests = "pass"
            if review != "fail" and proof["review"] == "pass":
                review = "pass"
    if signal == "done":
        signal = verification.assessment(db, row, tests, review) or signal
    reported = payload.get("tools", [])
    if not isinstance(reported, list) or any(
        not isinstance(tool, str) for tool in reported
    ):
        raise ValueError("Invalid tool report")
    tools = sorted(set(reported).intersection(available_tools))
    known = {
        "ls",
        "rg",
        "git",
        "find",
        "grep",
        "cat",
        "head",
        "tail",
        "wc",
        "sed",
        "awk",
        "jq",
        "go",
        "cargo",
        "python",
        "node",
        "bf-check",
        "bf-queue",
    }
    for item in reported:
        if item and item.split(" ", 1)[0] in known:
            tools.append(item.split(" ", 1)[0])
    state = (
        "completed"
        if signal == "done"
        else "blocked"
        if signal in ("blocked", "scope", "needs_input")
        else "failed"
    )
    previous = json.loads(row["tools"] or "[]")
    history.record_attempt(db, job, row["retries"], signal=signal)
    history.update(
        db,
        job,
        tests=tests,
        review=review,
        tools=json.dumps(sorted(set(previous + tools))),
        phase="delivery" if state == "completed" else row["phase"],
        status=state,
        issue=None if signal == "done" else signal,
        regression=max(row["regression"], int(signal == "regression")),
        quality="unknown" if signal == "done" else "partial",
    )
    return signal
