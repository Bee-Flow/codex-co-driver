"""One interpretation boundary for the local policy and the isolated adviser."""

from copy import deepcopy

import frames6
import lexical6

# Evaluated independently of the semantics. See phase6/PROTOCOL.md.
USE_CONCEPTS = True
AUTO_INTENT = True
AUTO_LEAD = False
EXTRA = {"writing", "translation", "planning", "data", "operations", "other"}
READ_GOALS = {"research", "discovery", "review", "planning"}
FIXED_ROLES = {"architect", "reviewer", "orchestrator", "migration"}


def analyze(category, parsed):
    text = parsed["text"]
    ws = lexical6.tokens(text[:2800])
    profile = lexical6.infer(text)
    if category in ("visual", "architecture", "migration", "refactor"):
        return category, False, profile
    frame = parsed.get("request_frame")
    if frame == "brief":
        return "writing", False, profile
    if frame == "estimate":
        return "research", False, profile
    if parsed["permission"] == "write":
        if frame == "capability":
            return "implementation", False, profile
        if frame == "remedy":
            return (
                (
                    "performance"
                    if set(ws) & {"slow", "traag", "langzaam", "performance", "latency"}
                    else "debugging"
                ),
                False,
                profile,
            )
    product = (
        parsed["permission"] == "write"
        and frames6.greenfield(text)
        and not parsed["restricted"]
    )
    if parsed["action"] == "prompt":
        return "writing", False, profile
    if parsed.get("followup") or not ws or len(text) > 16000:
        return category, False, profile
    if product and category not in ("migration", "refactor", "architecture", "visual"):
        return "implementation", True, profile
    if parsed.get("structured") and "research" in parsed["goals"]:
        # A diagnostic followed by an explicit remedy is an execution task.
        if set(ws) & {
            "traag",
            "langzaam",
            "slow",
            "latency",
            "snelheid",
            "speed",
            "performance",
        } or ("lang" in ws and "duren" in ws):
            return "performance", False, profile
        if category in READ_GOALS:
            return "implementation", False, profile
    if category in ("visual", "architecture", "migration", "refactor", "review"):
        return category, False, profile
    if parsed.get("answer_artifact"):
        return (
            (
                "planning"
                if parsed["action"] == "plan"
                or set(ws) & {"planning", "roadmap", "stappenplan"}
                else "writing"
            ),
            False,
            profile,
        )
    if not USE_CONCEPTS or not profile or profile["ood"]:
        return category, False, profile
    target = profile["intent"]
    decisive = profile["margin"] >= 0.045 and profile["confidence"] >= 0.43
    if (
        decisive
        and len(parsed["change_clauses"]) < 2
        and category not in ("visual", "migration", "architecture", "refactor")
        and not parsed["feedback_only"]
    ):
        if (
            target in EXTRA
            and parsed["permission"] != "write"
            and not parsed["restricted"]
        ):
            return target, False, profile
        if category in ("implementation", "research", "documentation") and target in (
            "performance",
            "testing",
            "integration",
            "debugging",
            "infrastructure",
            "documentation",
        ):
            return target, False, profile
    return category, False, profile


def post(plan, greenfield, profile, parsed):
    if profile:
        plan["concept6"] = profile
        # A generic default has little evidential value in an unfamiliar domain.
        # Limit the prototype to interpretation of low-risk, non-writing answers.
        if (
            plan["category"] == "implementation"
            and plan["read_only"]
            and plan["risk"] != "high"
            and not profile["ood"]
            and profile["confidence"] >= 0.25
            and not parsed["followup"]
            and not parsed["restricted"]
            and not parsed["structured"]
            and plan["action"] == "question"
            and not parsed["has_data"]
            and profile["intent"]
            not in {"visual", "architecture", "migration", "refactor", "implementation"}
        ):
            plan["category"] = profile["intent"]
            plan["primary_goal"] = profile["intent"]
            plan["stages"] = [profile["intent"]]
            plan["confidence"] = min(0.69, profile["confidence"])
    if greenfield and not plan["read_only"] and plan["primary_goal"] != "rebuild":
        plan.update(
            project_wide=True,
            scope="project",
            broad=True,
            routine=False,
            difficult=True,
            complexity=max(4, plan["complexity"]),
            risk="high",
            context="large",
            estimated_minutes=max(60, plan["estimated_minutes"]),
            role="architect",
            stages=["research", "design", "implementation", "verification"],
        )
        plan["specialists"] = list(
            dict.fromkeys(["architect", "engineer", "tester", *plan["specialists"]])
        )
    if (
        plan["read_only"]
        and plan["category"] in EXTRA
        and plan["action"] not in ("prompt", "confirm")
    ):
        plan["primary_goal"] = plan["category"]
        plan["stages"] = [plan["primary_goal"]]
    if (
        plan["read_only"]
        and plan["category"] in EXTRA
        and not plan["broad"]
        and not plan["integrity"]
        and plan["risk"] != "high"
    ):
        plan.update(
            complexity=2,
            context="small",
            estimated_minutes=10,
            risk="low",
            role="writer"
            if plan["category"] in ("writing", "translation", "planning")
            else "researcher",
        )
    if (
        parsed.get("structured")
        and plan["permission"] == "write"
        and "research" in parsed["goals"]
    ) and "research" not in plan["stages"]:
        plan["stages"].insert(0, "research")
    plan["specialists"] = list(dict.fromkeys([plan["role"], *plan["specialists"]]))
    if profile and (profile["ood"] or profile["intent"] != plan["category"]):
        plan["confidence"] = min(0.69, plan["confidence"])
    return plan


def fuse(plan, obs, catalog, *, intent=False, lead=False):
    """Refine a prior only within an already approved authority and capacity envelope."""
    import orchestra
    import routeplan
    import routing
    import strategy3
    import understanding

    original = strategy3.labels(plan)
    x = understanding.validate({k: obs[k] for k in (*understanding.FIELDS, "scores")})
    if (
        plan["mode"] != "auto"
        or plan["choice_reason"] != "prior"
        or plan["role"] in FIXED_ROLES
        or plan["risk"] == "high"
        or plan["primary_goal"] == "rebuild"
        or plan["action"] in ("prompt", "plan", "confirm", "feedback")
        or any(
            plan.get(k)
            for k in (
                "blocked",
                "feedback_only",
                "requested_helpers",
                "requested_roles",
                "conflict",
                "visual",
                "migrating",
                "restricted",
                "followup",
                "limited",
                "budget_low",
                "sampled",
                "execute_attachment",
            )
        )
        or x["execute"] != original["execute"]
        or x["scope"] != original["scope"]
    ):
        return False
    candidate = deepcopy(plan)
    target = x["intent"]
    if (
        intent
        and x["scores"]["intent"] >= 0.8
        and target not in ("architecture", "migration", "visual", "review", "refactor")
        and (plan["read_only"] or target not in READ_GOALS)
    ):
        candidate["category"] = target
        if (
            candidate["primary_goal"] == plan["category"]
            or candidate["primary_goal"] == "question"
        ):
            candidate["primary_goal"] = target
            # Keep the existing execution DAG and verification obligations.
        candidate["confidence"] = min(0.95, x["scores"]["intent"])
    if (
        lead
        and x["scores"]["family"] >= 0.8
        and x["scores"]["complexity"] >= 0.75
        and not plan["team"]["steps"]
    ):
        level = understanding.LEVELS.index(x["complexity"]) + 1
        # A classifier cannot downgrade a complex or high-risk lead, or start a team.
        if (
            (
                level >= plan["complexity"]
                or (
                    level == 2
                    and plan["complexity"] == 3
                    and plan["read_only"]
                    and not plan["difficult"]
                    and not plan["shared"]
                )
            )
            and (level < 4 or x["family"] == "astra")
            and (level < 3 or x["family"] in ("sol", "astra"))
        ):
            model, effort = strategy3.lead(plan, x, catalog)
            if (
                routing.family_of(model) == x["family"]
                and model != plan["model"]
                and model in routing.candidates(catalog)
            ):
                candidate.update(
                    model=model,
                    effort=effort,
                    complexity=level,
                    choice_reason="semantic",
                    context=["small", "small", "medium", "large", "large"][level - 1],
                    estimated_minutes=[3, 10, 25, 60, 120][level - 1],
                )
                candidate["reasons"] = [
                    *plan["reasons"],
                    "Validated task-only opinion on workload",
                ]
    if strategy3.labels(candidate) == original:
        return False
    candidate["orchestration"] = orchestra.build(candidate, catalog, advice=obs)
    routeplan.validate(candidate)
    plan.update(candidate)
    return True
