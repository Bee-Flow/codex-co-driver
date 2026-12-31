"""No execution hooks. Rebuild recommendations from an independent development ledger."""

import re

import learn8


def team(plan, text):
    # Never turn an after-review into a start seat or change the execution plan.
    later = [s for s in plan["team"]["steps"] if s["phase"] == "after"]
    existing = bool(plan["team"]["optional_parallel"])
    bounds = plan["decision8c"]["bounds"]
    explicit = bool(plan.get("agents_requested"))
    can = (
        not bounds["solo"]
        and bounds["lanes"] is not None
        and bounds["lanes"] <= 2
        and not bounds["low"]
        and not plan.get("forbidden_roles")
        and not plan.get("limited")
        and plan["mode"] == "auto"
    )
    units = re.search(
        r"\b(?:independent(?:ly)?|parallel|apart|separately|onafhankelijk\w*|los van elkaar|in parallel)\b",
        text,
        re.IGNORECASE,
    )
    research = (
        plan["read_only"]
        and plan["decision8c"]["next"] in ("research", "answer")
        and (
            len(plan["decision8c"]["steps"]) > 1
            or re.search(r"\b(?:two|both|twee|beide)\b", text, re.IGNORECASE)
        )
    )
    return {
        "solo": existing and explicit,
        "existing": existing,
        "shadow": existing or bool(can and units and research),
        "after": len(later),
        "review": plan["independent_review"],
        "dispatch": False,
    }


def recommend(rows, proof, query):
    # Trusted experiment host owns the roster. A partial cohort cannot create an offer.
    if (
        not rows
        or len(rows) != len(proof)
        or len({r["job"] for r in rows}) != len(rows)
    ):
        return None
    for row in rows:
        binding = (
            row["contract"],
            row["thread"],
            row["actual"],
            row["actual_effort"],
            row["retries"],
            row["provider_retries"],
        )
        if (
            proof.get(row["job"])
            != ("development", "independent", binding, "verified_success")
            or row["status"] != "verified_success"
            or row["regression"]
            or row["corrected"]
            or not row["eligible"]
            or not row["ledger"]
        ):
            return None
    snapshot = learn8.fit(rows)
    if snapshot.report["automatic_promotion"] or snapshot.lookup(query) is None:
        return None
    return snapshot.report["proposals"]
