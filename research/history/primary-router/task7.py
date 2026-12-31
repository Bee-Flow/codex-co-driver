"""Semantic estimates are facts about the request, never capability tokens."""

from copy import deepcopy
from dataclasses import asdict, dataclass
from typing import Literal

import advice5
import orchestra
import routeplan
import routing
import strategy3
import teams
import understanding as u

# Each flag has its own paired activation gate. Keep the local authority ceiling.
INTENT = True
DEPTH = True
LEAD = True
TEAM = False


@dataclass(frozen=True)
class Task:
    version: Literal[1]
    source: str
    primary: str
    secondary: tuple[str, ...]
    requested_edits: bool | None
    deliverables: tuple[str, ...]
    scope: str
    complexity: str
    risk: str
    restrictions: tuple[str, ...]
    dependencies: tuple
    expertise: tuple[str, ...]
    tools: tuple[str, ...]
    work: str
    verification: tuple[str, ...]
    recommended_family: str
    recommended_effort: str
    recommended_team: str
    agents: tuple[str, ...]
    parallel: bool
    confidence: dict
    uncertainty: tuple[str, ...]


def snapshot(p, obs=None, source="local", flags=()):
    label = obs or strategy3.labels(p)
    limits = list(p.get("operation_limits", []))
    for k in ("solo", "read_only", "restricted", "conflict", "feedback_only"):
        if p.get(k):
            limits.append(k)
    edit = label["execute"] == "yes"
    reasons: list[str] = list(flags)
    facts = p.get("request_facts")
    if facts:
        if not obs:
            edit = {"change": True, "response": False, "unknown": None}[
                facts["intended"]
            ]
        elif facts["intended"] == "change" and not edit:
            reasons.append("disputed deliverable")
            edit = True
        if facts["timing"] != "now" or edit is None:
            reasons.append(facts["reason"])
    if edit == p["read_only"]:
        reasons.append("policy disagreement")
    if label["scope"] != p["scope"]:
        reasons.append("scope disagreement")
    graph = p["orchestration"]["packages"]
    record = Task(
        1,
        source,
        label["intent"],
        tuple(p["secondary_goals"]),
        edit,
        tuple(p["stages"]),
        label["scope"],
        label["complexity"],
        p["risk"],
        tuple(limits),
        tuple((n["id"], tuple(n["needs"])) for n in graph),
        tuple(dict.fromkeys([*p["specialists"], *([obs["expertise"]] if obs else [])])),
        tuple(p["tools"]),
        label.get("work", "none"),
        tuple(p["verification"]),
        label["family"],
        effort(label["complexity"]),
        label["team"],
        tuple(s["native"] for s in p["team"]["steps"]),
        p["parallelizable"],
        label.get("scores", {"intent": p["confidence"]}),
        tuple(reasons),
    )
    p["task7"] = asdict(record)


def effort(depth):
    return ("low", "medium", "medium", "high", "high")[u.LEVELS.index(depth)]


def select(p, x, cat):
    keep = (p["model"], p["effort"])
    if (
        p["choice_reason"] != "prior"
        or p["mode"] != "auto"
        or p["risk"] == "high"
        or p["role"] in {"architect", "migration", "orchestrator", "reviewer"}
    ):
        return keep
    if x["scores"]["family"] < 0.60 or x["scores"]["complexity"] < 0.55:
        return keep
    level = u.LEVELS.index(x["complexity"]) + 1
    family = x["family"]
    if level >= 4 or x["intent"] in {"architecture", "migration"}:
        family = "astra"
    elif level >= 3 and family in {"terra", "luna"}:
        family = "sol"
    elif family == "luna":
        family = "terra"
    wanted = effort(x["complexity"])
    if x["intent"] in {"architecture", "migration"}:
        wanted = "high"
    if p["difficult"] or p["shared"] or p["independent_review"]:
        if family == "terra" or routing.family_of(p["model"]) == "astra":
            return keep
        if wanted == "low":
            wanted = "medium"
    for model, spec in routing.candidates(routing.execution_catalog(cat)).items():
        if routing.family_of(model) != family or wanted not in spec["efforts"]:
            continue
        if p["team"]["steps"] and spec.get("multi_agent") != "v2":
            continue
        return model, wanted
    return keep


def integrate(plan, observation, catalog, *, db=None, context=None):
    """Compile a fresh graph atomically. Never augment path or edit permissions."""
    x = advice5.validated(observation)
    if (
        plan["mode"] != "auto"
        or plan["choice_reason"] != "prior"
        or any(
            plan.get(k) and not (k == "restricted" and plan.get("inferred_outputs8c"))
            for k in (
                "visual",
                "blocked",
                "limited",
                "budget_low",
                "followup",
                "execute_attachment",
                "conflict",
                "restricted",
                "sampled",
                "has_attachments",
            )
        )
    ):
        return False
    p = deepcopy(plan)
    base = strategy3.labels(p)
    disagree = base["execute"] != x["execute"]
    protected = (
        p["action"] in {"feedback", "prompt", "plan", "confirm"}
        or p["primary_goal"] == "rebuild"
    )
    if not p["read_only"] and x["execute"] == "no":
        p.update(
            permission="read",
            read_only=True,
            action="research",
            stages=["research"],
            primary_goal="research",
        )
    if INTENT and not protected and x["scores"]["intent"] >= 0.55:
        p["category"] = x["intent"]
        p["confidence"] = min(0.95, x["scores"]["intent"])
        if not p["read_only"] or p["primary_goal"] in {
            base["intent"],
            "question",
            "research",
        }:
            p["primary_goal"] = x["intent"]
            if p["read_only"]:
                p["stages"] = [
                    "research" if x["intent"] == "implementation" else x["intent"]
                ]
    if DEPTH and x["scores"]["complexity"] >= 0.55:
        floor = (
            4
            if p["risk"] == "high" or p["primary_goal"] == "rebuild"
            else 3
            if p["shared"] or p["difficult"]
            else 1
        )
        level = max(floor, u.LEVELS.index(x["complexity"]) + 1)
        p.update(
            complexity=level,
            context=("small", "small", "medium", "large", "large")[level - 1],
            estimated_minutes=(3, 10, 25, 60, 120)[level - 1],
        )
    if not p["read_only"] and p["category"] in {"architecture", "migration"}:
        # Never replace the specialist route with an unsupported weak prior.
        p.update(
            risk="high", independent_review=True, complexity=max(4, p["complexity"])
        )
    if LEAD and not (disagree and plan["read_only"]):
        model, reasoning = select(plan, x, catalog)
        if (model, reasoning) != (p["model"], p["effort"]):
            p.update(model=model, effort=reasoning, choice_reason="semantic")
    if (
        p["risk"] == "high"
        and plan["risk"] != "high"
        and (
            routing.family_of(p["model"]) != "astra" or p["effort"] in {"low", "medium"}
        )
    ):
        p.update(
            model=plan["model"],
            effort=plan["effort"],
            choice_reason=plan["choice_reason"],
        )
        p.update(
            permission="read",
            read_only=True,
            action="research",
            stages=["research"],
        )
    if (
        p["category"] != base["intent"]
        and p["role"] not in {"architect", "migration", "orchestrator", "reviewer"}
        and not p["requested_roles"]
    ):
        target = routing.ROLES.get(
            p["category"],
            {
                "translation": "writer",
                "writing": "writer",
                "planning": "researcher",
                "data": "researcher",
            }.get(p["category"]),
        )
        if (
            target in {"frontend", "backend", "database"}
            and target not in plan["specialists"]
        ):
            target = None
        if (
            target
            and target not in {"reviewer", "scout", "researcher"}
            and not p["read_only"]
        ):
            p.update(role=target, profile=routing.PROFILES[target])
        if target and target != p["role"]:
            p["specialists"] = list(dict.fromkeys([*p["specialists"], target]))
        elif target:
            p["specialists"] = list(dict.fromkeys([target, *p["specialists"]]))
    if p["category"] == "migration" and not p["read_only"]:
        p.update(integrity=True, migrating=True, refactor=True)
    if p["category"] == "refactor" and not p["read_only"] and p["broad"]:
        p["refactor"] = True
    if p["category"] == "visual":
        p.update(visual=True)
    if p["read_only"] and not plan["read_only"]:
        p.update(
            feedback_first=False,
            feedback_after=False,
            profile=routing.PROFILES["researcher"],
        )
    # Preserve all requested and mandatory work. A recommendation alone may not
    # create lanes, write packages, or additional workers.
    approved = tuple((step["native"], step["phase"]) for step in plan["team"]["steps"])
    team = p["team"]
    if (
        p["read_only"] != plan["read_only"]
        or p["independent_review"] != plan["independent_review"]
        or p["visual"] != plan["visual"]
    ):
        team = teams.assignment(p, catalog, approved, db=db)
        team.update(requested=True, request_count=len(team["steps"]))
        if p["agents_requested"] and not team["steps"]:
            team["solo"] = True
    elif (
        TEAM
        and x["team"] == "solo"
        and not any(
            p[k]
            for k in (
                "agents_requested",
                "independent_review",
                "shared",
                "migrating",
                "visual",
            )
        )
        and not p["requested_roles"]
    ):
        team = teams.assignment(p, catalog, (), db=db)
    # Rebuild dependencies and the native plan together before binding consent.
    native = team.get("matching_native_role")
    if native and (native["model"], native["effort"]) != (p["model"], p["effort"]):
        team["matching_native_role"] = None
    original_id = p["plan_id"]
    if p["read_only"] and not plan["read_only"] and "decision8c" in p:
        p["decision8c"].update(next="block", reason="legacy-veto")
        for item in p["decision8c"]["steps"]:
            if item["action"] == "execute":
                item.update(action="block", reason="legacy-veto", needs_consent=False)
    routeplan.assemble(p, team)
    p["plan_id"] = original_id
    p["orchestration"] = orchestra.build(p, catalog, advice=x)

    def owners(route):
        return sorted(
            (n["id"], n["owner"])
            for n in route["orchestration"]["packages"]
            if n["write"]
        )

    if not p["read_only"] and owners(p) != owners(plan):
        raise ValueError("Changed write boundaries")
    if plan["read_only"] and not p["read_only"]:
        raise ValueError("Permission escalation")
    if any(
        n["write"] and (p["read_only"] or n["owner"] != "lead")
        for n in p["orchestration"]["packages"]
    ):
        raise ValueError("Invalid owner")
    if p["team"]["steps"] and (p["solo"] or plan["team"]["solo"]):
        raise ValueError("Delegation blocked")
    if (
        p["orchestration"]["blockers"]
        and not plan["orchestration"]["blockers"]
        and not p["read_only"]
    ):
        p.update(
            permission="read",
            read_only=True,
            action="research",
            stages=["research"],
            feedback_first=False,
            feedback_after=False,
            profile=routing.PROFILES["researcher"],
        )
        team = teams.assignment(p, catalog, approved, db=db)
        team.update(requested=True, request_count=len(team["steps"]))
        if p["read_only"] and not plan["read_only"] and "decision8c" in p:
            p["decision8c"].update(next="block", reason="legacy-veto")
            for item in p["decision8c"]["steps"]:
                if item["action"] == "execute":
                    item.update(
                        action="block", reason="legacy-veto", needs_consent=False
                    )
        routeplan.assemble(p, team)
        p["plan_id"] = original_id
        p["orchestration"] = orchestra.build(p, catalog)
    before = {n["id"]: n for n in plan["orchestration"]["packages"] if n["write"]}
    for node in p["orchestration"]["packages"]:
        if node["write"]:
            original = before[node["id"]]
            for k in ("expertise", "acceptance", "verify"):
                node[k] = original[k]
    if any((n["native"], n["phase"]) not in approved for n in p["team"]["steps"]):
        raise ValueError("Added a worker")
    routeplan.validate(p)
    info = p["insight"]
    if disagree:
        info["hint"] = "Conflicting action signals. This turn stays read-only."
    info.update(
        confidence=p["confidence"],
        can_apply=bool(
            disagree
            and plan["read_only"]
            and info.get("can_apply")
            and not p["visual"]
            and (p["model"], p["effort"])
            != (info["suggestion"]["model"], info["suggestion"]["effort"])
            and p["risk"] == plan["risk"]
        ),
        status="Automatic task interpretation. Edit limits remain in force.",
        reason=f"{p['category']}, {p['risk']} risk, Terra task assessment",
    )
    if p["orchestration"]["plan_id"] != original_id:
        raise ValueError("Mismatched graph")
    if p["read_only"] and "write_scope" in p:
        p["write_scope"] = "none"
    snapshot(p, x, "terra_low", info["flags"])
    plan.update(p)
    return True
