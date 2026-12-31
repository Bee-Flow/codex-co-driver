"""Non-authoritative strategies. Keep evaluation and production decisions on the same path."""

import compact3
import understanding as u


def labels(p):
    return {
        "intent": p["category"],
        "scope": p["scope"],
        "execute": "no" if p["read_only"] else "yes",
        "complexity": u.LEVELS[p["complexity"] - 1],
        "family": p["model"].rsplit("-", 1)[-1],
        "team": "team" if p["team"]["steps"] else "solo",
    }


def local(p, text, kind="student"):
    audit = compact3.assess(text, p, kind)
    original = labels(p)
    new = original.copy()
    for k in ("intent", "execute"):
        if not audit[k]["ood"] and audit[k]["prob"] >= 0.78:
            new[k] = audit[k]["label"]
    return new, audit


def gate(p, audit):
    if p.get("choice_reason") in ("history", "override") or p.get("mode") != "auto":
        return "preference"
    if p.get("blocked") or p.get("budget_low") or p.get("limited"):
        return "capacity"
    if (
        (p.get("restricted") and not p.get("inferred_outputs8c"))
        or p.get("conflict")
        or p.get("primary_goal") == "rebuild"
        or p.get("execute_attachment")
    ):
        return "policy"
    if p.get("has_attachments") or p.get("sampled") or "context" in audit["flags"]:
        return "context"
    return "consult" if audit["flags"] else "settled"


def reason_level(p):
    # Independent work factors. Avoid using prompt length as a proxy for effort.
    factors = []
    if p.get("components", 1) > 1:
        factors.append("components")
    if p.get("project_wide") or p.get("primary_goal") == "rebuild":
        factors.append("breadth")
    if p.get("shared") or p.get("role") == "architect":
        factors.append("contracts")
    if p.get("migrating") or p.get("integrity"):
        factors.append("data")
    if p.get("difficult") or p.get("conflict"):
        factors.append("uncertainty")
    if len(set(p.get("specialists", []))) > 2:
        factors.append("expertise")
    if len(p.get("verification", [])) > 2:
        factors.append("verification")
    return factors


def choose(p, audit, local_result, prediction, available, primary=False):
    base = labels(p)
    proposal = local_result.copy()
    selection = gate(p, audit)
    if not primary and selection in ("context", "policy", "preference", "capacity"):
        return base
    if prediction and (primary or selection == "consult"):
        x = u.validate(prediction)
        for k in u.FIELDS:
            if primary or x["scores"][k] >= (
                {"execute": 0.70, "intent": 0.45, "scope": 0.58}.get(k, 0.50)
            ):
                proposal[k] = x[k]
        if not primary:
            factors = reason_level(p)
            floor = (
                4
                if "contracts" in factors and "data" in factors or len(factors) >= 4
                else 3
                if len(factors) >= 2
                else 1
            )
            if p["risk"] == "high":
                floor = max(4, floor)
            level = max(floor, u.LEVELS.index(proposal["complexity"]) + 1)
            proposal["complexity"] = u.LEVELS[level - 1]
            if level >= 4:
                proposal["family"] = "astra"
            elif level >= 3 and proposal["family"] == "luna":
                proposal["family"] = "sol"
            if (
                p["team"]["solo"]
                or p.get("forbidden_roles")
                or p["parallelism"] < 2
                and p.get("limited")
            ):
                proposal["team"] = "solo"
    if proposal["family"] not in available:
        proposal["family"] = base["family"]
    return proposal


def lead(p, proposal, catalog):
    import routing

    keep = (p["model"], p["effort"])
    if (
        p.get("choice_reason") in ("history", "override")
        or p.get("mode") != "auto"
        or p.get("visual")
    ):
        return keep
    target = proposal["family"]
    if target == keep[0].rsplit("-", 1)[-1]:
        return keep
    for name, spec in routing.candidates(catalog).items():
        if routing.family_of(name) != target:
            continue
        if p["team"]["steps"] and spec.get("multi_agent") != "v2":
            continue
        effort = ["low", "medium", "medium", "high", "high"][
            u.LEVELS.index(proposal["complexity"])
        ]
        options = spec["efforts"]
        for e in (effort, spec.get("default_effort"), "medium", "high", *options):
            if e in options:
                return name, e
    return keep
