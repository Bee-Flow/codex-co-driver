"""One veto on an otherwise authorized BVWR promotion. No effect on other choices."""


def assess(x, result):
    s = x.state
    distance = x.scores[2] - x.cut
    raw = result["steps"]["R"]["calls"][0]["output"]["score"]
    if s.conflict and s.dependencies:
        return True, "cross-component conflict"
    if s.repeat:
        return True, "same cause after distinct repair"
    if x.semantic == "A" and x.certainty >= 0.8 and raw >= 0.44:
        return True, "complex request"
    if s.environment:
        return False, "environment"
    if s.failures:
        # Legacy hosts supply verified revisions without repair attribution.
        # Count independent observations, never infer a repair from the revision.
        revisions = set()
        for suite, cause, attempt, repair, revision in s.attempts:
            if not attempt and not repair and revision:
                revisions.add((suite, cause, revision))
        if (
            result["steps"]["W"].get("why") == "override"
            and not s.advanced
            and len({pair[:2] for pair in revisions}) < len(revisions)
        ):
            return True, "persistent across verified revisions"
        # Neither the W vote nor the failure-inflated V gap is corroboration.
        if distance >= 3 * x.margin and raw >= 0.60:
            return True, "strong independent request"
        return False, "progress" if s.advanced else "unconfirmed recurrence"
    if s.advanced or s.recovered:
        return False, "verified progress"
    # A one-level step from High needs less support than skipping Sol levels.
    compact = result["steps"]["R"]["calls"][1]["output"]["score"]
    if s.previous == 2 and compact >= 0.44:
        return True, "context supports next level"
    if (
        x.semantic == "S"
        and x.certainty >= 0.75
        and raw < 0.60
        and (distance < 3 * x.margin or x.certainty >= 0.95)
    ):
        return False, "simple scope"
    return True, "retain proposal"


def filter_proposal(x, arm, result, q, waiting, recent=()):
    s = x.state
    if not (0 <= s.previous < 3 and q == 3 and arm in ("P", "Wait", "W1", "Q", "Rule", "Linear", "R")):
        return q
    steps = result["steps"]
    if arm == "Wait":
        allow, why = waiting, "recheck" if waiting else "defer"
    elif arm == "W1":
        allow = not (steps["W"]["before"] < 3 and sum(n for _, n in s.failures) == 1)
        why = "single failure" if not allow else "retain"
    else:
        allow, why = assess(x, result)
    sol = next(
        (v for v in (steps["W"]["before"], result["b"], result["cap"]) if v < 3), 2
    )
    if result["b"] == 3 and s.failures:
        sol = 2  # unresolved-work floor before the repeated-failure override
    result["gate"] = {"why": why, "allow": allow, "sol": sol}
    if arm in ("Q","Rule","Linear","R") and not allow and why == "unconfirmed recurrence":
        try:
            from scopeq import evidence
            from scope8r import note as decision_note
            note = evidence(x, recent) if arm=="Q" else decision_note(x,recent,arm,result)
        except Exception as fault:
            result["scope_failure"]=type(fault).__name__
            note = None
        if note:
            result["scope_delta"] = note
            result["gate"].update(allow=True, why="changed joint requirement", veto=why)
            return 3
    return 3 if allow else sol
