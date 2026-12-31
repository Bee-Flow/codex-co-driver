"""Field-level shadow decision. Only the local RoutePlan owns execution authority."""

import routing
import strategy3
import understanding

VERSION = "paired-v6.0"


def selective(audit):
    """Would an in-domain near-threshold agreement be safe to skip? Shadow only."""
    return "uncertain" in audit["flags"] and not (
        set(audit["flags"]) == {"uncertain"}
        and audit["intent"]["prob"] >= 0.70
        and audit["execute"]["prob"] >= 0.80
    )


def propose(plan, audit, fast, obs, catalog):
    # The proposal can detect implicit work even when execution policy vetoes it.
    prediction = {k: obs[k] for k in (*understanding.FIELDS, "scores")}
    pred = understanding.validate(prediction)
    labels = strategy3.labels(plan)
    if strategy3.gate(plan, audit) != "consult" or plan.get("visual"):
        return {
            "version": VERSION,
            "semantics": labels,
            "assignment": labels,
            "consult": False,
        }
    pool = [routing.family_of(k) for k in routing.candidates(catalog)]
    sem = strategy3.choose(plan, audit, fast, pred, pool)
    sem["family"] = pred["family"]
    if pred["scores"]["execute"] >= 0.70:
        sem["execute"] = pred["execute"]
    else:
        sem["execute"] = labels["execute"]
    executable = dict(sem, execute=labels["execute"], scope=labels["scope"])
    # A classification never expands scope, spawns new roles, or relaxes hard gates.
    if (
        plan["risk"] == "high"
        or plan["independent_review"]
        or plan.get("requested_helpers")
        or plan.get("requested_roles")
    ):
        executable["team"] = labels["team"]
    if plan["team"]["solo"] or plan.get("forbidden_roles") or plan["parallelism"] < 2:
        executable["team"] = "solo" if not plan["team"]["steps"] else labels["team"]
    if plan["risk"] == "high" or plan["role"] in (
        "reviewer",
        "architect",
        "orchestrator",
        "migration",
    ):
        executable["family"] = labels["family"]
    if executable["family"] not in pool:
        executable["family"] = labels["family"]
    lead, effort = strategy3.lead(plan, executable, catalog)
    executable["family"] = routing.family_of(lead)
    return {
        "version": VERSION,
        "semantics": sem,
        "assignment": executable,
        "consult": selective(audit),
        "model": lead,
        "effort": effort,
    }
