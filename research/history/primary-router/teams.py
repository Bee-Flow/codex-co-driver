"""Map task responsibilities to installed Codex roles. The current T3 lead owns delegation."""

import tomllib

import discovery
import history
import routing
import team8f

NATIVE = {
    "scout": "Map callers and affected tests without edits.",
    "analyst": "Check boundary cases and test gaps from a separate angle. Read only.",
    "engineer": "Implement one independently owned slice, including focused tests.",
    "ui_writer": "Implement one independently owned visual slice and test its states.",
    "visual": "Verify the integrated UI on phone and desktop. Read only.",
    "reviewer": "Independently review the final integrated revision and report substantive issues.",
}


def roles(catalog):
    pool = routing.candidates(catalog)
    result = {}
    for name, purpose in NATIVE.items():
        path = discovery.LAUNCHER.parent / "roles" / (name + ".toml")
        try:
            spec = tomllib.loads(path.read_text())
            model = spec["model"]
            effort = spec["model_reasoning_effort"]
            if (
                spec["name"] != name
                or model not in pool
                or effort not in pool[model]["efforts"]
                or (
                    name == "reviewer"
                    and (routing.family_of(model) != "astra" or effort != "high")
                )
            ):
                continue
        except (OSError, ValueError, TypeError, KeyError):
            continue
        result[name] = {
            "native": name,
            "model": model,
            "effort": effort,
            "purpose": purpose,
        }
    return result


# Automatic helpers are instructed to read only. They inherit the parent's sandbox.
START = {
    "reviewer": "Independently review the current revision and report findings without edits.",
    "scout": "Map callers, public entry points and the tests that cover them.",
    "analyst": "Check edge cases and test gaps independently of the lead.",
    "visual": "Check desktop and phone layouts against the brief.",
}
AFTER = {
    "reviewer": "Review the integrated revision for regressions and data loss.",
    "visual": "Check the finished UI on desktop and phone.",
}
SOLO = "[T3 Solo] Do not delegate. Run local checks and report any missing independent review."


def command(steps):
    """The short, visible delegation request attached to an eligible first message."""
    if not steps:
        return ""
    now = [step["native"] for step in steps if step["phase"] == "start"]
    after = [step["native"] for step in steps if step["phase"] == "after"]
    parts = ["[T3 Auto route] Use native Codex subagents for this task."]
    if now:
        parts.append("Start " + " and ".join(now) + " now.")
    if after:
        parts.append("After edits, use " + " and ".join(after) + ".")
    parts.append(
        "Helpers must not edit or delegate. Wait for findings and verify them."
    )
    return " ".join(parts)


def _requests():
    # Match the entire, finite UI vocabulary. Do not feed our own words back
    # to the language classifier, infer privileges from a marker or parse free text.
    yield (
        "[T3 Solo] Work without optional subagents for this task. Keep mandatory checks.",
        (),
    )
    for now in (
        (),
        ("scout",),
        ("analyst",),
        ("scout", "analyst"),
        ("analyst", "scout"),
        ("visual",),
        ("visual", "reviewer"),
        ("reviewer",),
        ("scout", "reviewer"),
        ("analyst", "reviewer"),
        ("reviewer", "analyst"),
        ("reviewer", "scout"),
    ):
        for later in ((), ("visual",), ("reviewer",), ("visual", "reviewer")):
            if not now and not later:
                continue
            steps = tuple((n, "start") for n in now) + tuple(
                (n, "after") for n in later
            )
            line = command([{"native": n, "phase": p} for n, p in steps])
            yield line, steps
            # An open desktop may still be using the previous immutable bundle.
            yield (
                line.replace(
                    "Helpers must not edit or delegate.", "Only the lead may edit."
                ),
                steps,
            )


DIRECTIVES = dict(_requests())


def separate(text):
    """Return the original objective. Ignore repeated copies on a retry."""
    task, sep, line = text.rstrip().rpartition("\n")
    line = line.strip()
    if sep and task.strip() and (line == SOLO or line in DIRECTIVES):
        task = task.rstrip()
        while task.endswith("\n" + line):
            task = task[: -(len(line) + 1)].rstrip()
        return task, DIRECTIVES.get(line, ())
    return text, None


def _fit(plan, catalog):
    """Skip optional work when there is no clear separate assignment."""
    if plan["solo"]:
        return "Single-agent request."
    if hold := plan.get("delegation8f", {}).get("hold"):
        return hold
    if plan["mode"] == "eco" or plan["budget_low"]:
        return "Conserving the remaining usage budget."
    if plan["limited"] and plan["parallelism"] < 2:
        return "Local capacity is reserved for the lead."
    if plan.get("sampled"):
        return "The task is too long to check all delegation constraints in preview."
    if (
        "active_lanes" in plan["resources"]
        and plan["resources"]["active_lanes"] is None
    ):
        return "Concurrent work could not be verified."
    if plan["parallelism"] < 2 and plan["agents_requested"]:
        return "One task lane is available."
    spec = catalog["models"].get(plan["model"], {})
    if spec.get("multi_agent") != "v2":
        return "Native delegation is unconfirmed for this model."
    if plan["agents_requested"] or (
        plan["independent_review"] and not plan["read_only"] and plan["parallelism"] > 1
    ):
        return ""
    if plan["routine"] or plan["category"] in ("documentation", "discovery"):
        return "A single lookup or writing pass is sufficient."
    if plan["category"] == "testing" and not (
        plan["shared"] or (plan["read_only"] and plan["broad"])
    ):
        return "One test run avoids duplicate work."
    if (
        (plan["project_wide"] or plan.get("scope") == "unspecified")
        and not plan["shared"]
        and 0 < (plan["index_entries"] or 0) <= 8
    ):
        return "Small project. Keep the work with one lead."
    if not (
        plan["broad"]
        or plan.get("scope") == "unspecified"
        or plan["shared"]
        or plan["migrating"]
        or (
            plan["difficult"]
            and plan["category"] in ("debugging", "performance", "visual", "review")
        )
    ):
        if plan.get("implicit_target"):
            return "Confirm the target before splitting up the work."
        return "One focused task."
    if plan["parallelism"] < 2:
        return "One task lane is available."
    return ""


def _steps(plan, available):
    """Bound parallel work by the live lane budget. A final review is a separate stage."""
    now = []
    after = []
    explicit = plan.get("requested_roles", [])
    if explicit and not plan["visual"]:
        for name in explicit:
            if name == "reviewer" and not plan["read_only"]:
                after.append(name)
            else:
                native = name if name in START else "analyst"
                if native not in now:
                    now.append(native)
        if plan["read_only"] and plan.get("requested_helpers") == 2 and len(now) == 1:
            now.append("analyst" if now[0] == "scout" else "scout")
    elif plan["visual"]:
        if plan["read_only"]:
            now.append("visual")
        else:
            after.append("visual")
    elif plan["read_only"] and plan.get("requested_helpers") == 2:
        now.extend(("scout", "analyst"))
    elif (
        plan.get("feedback_after")
        and plan["requested_helpers"] == 1
        and not (plan.get("scope") == "unspecified" or plan["broad"] or plan["shared"])
    ):
        # A single requested opinion belongs on the final revision.
        pass
    elif plan.get("scope") == "unspecified":
        now.append("scout")
    elif plan["migrating"] or plan["category"] in (
        "debugging",
        "performance",
        "architecture",
    ):
        now.append("analyst")
    elif plan["project_wide"] or plan["refactor"] or plan["read_only"]:
        now.extend(("scout", "analyst"))
    else:
        now.append("analyst")
    if plan["independent_review"] and not plan["read_only"] and "reviewer" not in after:
        after.append("reviewer")

    if (
        any(a["review_after"] for a in plan.get("actions8f", ()))
        and not plan["read_only"]
        and not plan["independent_review"]
    ):
        raise ValueError("Missing review obligation")
    req = plan.get("delegation8f", {})
    selection = plan.get("transition8f", {}).get("strategy")
    if req.get("implement_solo") or (req.get("after") and not req["desired"]):
        now = []
    elif selection in {"L", "fixed", "hold", "direct"} and not plan["agents_requested"]:
        # A specialist recommendation alone does not request another worker.
        now = []
    elif req.get("explicit_count"):
        # The composer permits two distinct roles across both phases.
        # A required review takes priority over an optional starter.
        if plan["read_only"] and not explicit and not plan["visual"]:
            now = ["reviewer" if req.get("reviewers") else "scout", "analyst"]
        if not explicit or plan["read_only"]:
            now += [
                x
                for x in ("analyst", "scout", "reviewer")
                if x not in now and x in available
            ]
        now = [x for x in now if x not in after][: min(req["desired"], 2 - len(after))]

    def get(names, phase, descriptions):
        for name in names:
            if name not in available:
                continue
            role = available[name]
            purpose = descriptions[name]
            if name == "scout" and plan.get("feedback_only"):
                purpose = "Check the proposal against actual callers and compatible behavior. Cite evidence."
            if name == "scout" and plan.get("scope") == "unspecified":
                purpose = "Find one bounded improvement, its callers, public contracts and baseline tests."
            if name == "analyst":
                if plan["migrating"]:
                    purpose = "Check preservation, rollback and migration test gaps."
                elif plan["category"] in ("performance", "debugging"):
                    purpose = (
                        "Test an alternate explanation against logs or existing tests."
                    )
                elif plan["shared"]:
                    purpose = (
                        "Check contract compatibility between the affected components."
                    )
            if name == "analyst" and plan.get("primary_goal") == "rebuild":
                purpose = "Investigate compatibility, data preservation, architectural alternatives and migration risk before design."
            if name == "analyst" and plan.get("feedback_first"):
                purpose = "Independently review the current behavior before edits. Report ranked findings, evidence and regression tests."
            if name == "analyst" and explicit:
                purpose = "Apply " + ", ".join(explicit) + " expertise. " + purpose
            if req.get("reviewers") and name != "reviewer":
                purpose += (
                    " Give an independent assessment of the requested review scope."
                )
            if req.get("links"):
                purpose += " Include all specified public source links in the brief and confirm receipt."
            yield dict(role, phase=phase, purpose=purpose)

    start = list(get(now, "start", START))[: max(0, plan["parallelism"] - 1)]
    return start + list(get(after, "after", AFTER))


def assignment(plan, catalog, requested=None, *, db=None):
    """Compute one reusable plan. The composer can request a subset, never increase capacity."""
    if "delegation_category" in plan:
        plan = dict(plan, category=plan["delegation_category"])
    available = roles(catalog)
    for blocked in plan.get("forbidden_roles", []):
        available.pop(blocked, None)
    if plan["role"] == "reviewer":
        worker = "reviewer"
    elif plan["visual"]:
        worker = "visual" if plan["read_only"] else "ui_writer"
    elif plan["read_only"]:
        worker = "scout" if plan["category"] == "discovery" else "analyst"
    else:
        worker = "engineer"
    candidate = available.get(worker)
    if candidate and (candidate["model"], candidate["effort"]) != (
        plan["model"],
        plan["effort"],
    ):
        candidate = None
    reason = _fit(plan, catalog)
    steps = [] if reason else _steps(plan, available)
    if (
        db is not None
        and steps
        and plan["mode"] == "auto"
        and not plan["agents_requested"]
        and not plan["independent_review"]
        and requested is None
        and "decision8c" not in plan
        and history.prefer_solo(db, plan)
    ):
        reason = "Comparable rated tasks had better first-pass results with one lead."
        steps = []
    import decide8c

    if decide8c.VARIANT == "solo" and not plan["agents_requested"]:
        steps = [s for s in steps if s["phase"] == "after"]
    if requested is not None:
        steps = [s for s in steps if (s["native"], s["phase"]) in requested]
        if not requested:
            reason = "Solo selected for this task."
    if (
        not steps
        and not reason
        and not plan["agents_requested"]
        and not plan["independent_review"]
    ):
        reason = "No immediate independent assignment was requested."
    if steps:
        reason = (
            "No target named. Map callers and tests before choosing one change."
            if plan.get("scope") == "unspecified"
            else "Independent feedback requested. Leave files unchanged."
            if plan.get("feedback_only")
            else "Review first, implement confirmed fixes and verify the integrated changes."
            if plan.get("feedback_first")
            else "Independent checks requested."
            if plan["agents_requested"]
            else "Data integrity and rollback need separate checks."
            if plan["migrating"]
            else "Check callers and the integrated revision separately."
            if plan["project_wide"]
            and plan["independent_review"]
            and not plan["read_only"]
            else "A wider search can reveal callers and missing tests."
            if plan["project_wide"]
            else "Multiple components share a contract."
            if plan["shared"]
            else "Independent checks cover different failure modes."
        )
    participation = team8f.describe(plan, steps, available, reason)
    return {
        "participation8f": participation,
        "matching_native_role": candidate,
        "optional_parallel": [s for s in steps if s["phase"] == "start"],
        "review_after_integration": available.get("reviewer")
        if plan["independent_review"]
        else None,
        "requires_contract_freeze": bool(plan["refactor"] or plan["shared"]),
        "steps": steps,
        "reason": participation["deviation"]
        or reason
        or "No eligible independent role is available.",
        "requested": requested is not None,
        "request_count": len(requested) if requested is not None else None,
        "solo": plan["solo"] or requested == (),
    }


def brief(plan, *, dispatch=False):
    team = plan.get("team") or {}
    parts = []
    steps = team.get("steps", [])
    if plan.get("scope") == "unspecified" and not plan["read_only"]:
        parts.append(
            "The refactor target is unspecified. Before edits, wait for any assigned scout, "
            "check callers and baseline tests, and choose one justified, behavior-preserving slice. "
            "Reassess risk with t3-router dry-run - using a generic description. Freeze public contracts. "
            "Do not expand to a repository rewrite. Report other opportunities separately."
        )
    if plan.get("feedback_first"):
        parts.append(
            "First review the current behavior independently and collect any assigned early findings. Verify and deduplicate them before editing. Implement the supported fixes in scope, run regression checks and collect any assigned review of the final revision."
        )
    if plan.get("forbidden_roles"):
        parts.append(
            "Never use excluded roles: " + ", ".join(plan["forbidden_roles"]) + "."
        )
    if team.get("solo"):
        parts.append(
            "Respect Solo. Do not delegate. Keep local checks and report missing independent review."
        )
    elif steps and (dispatch or team["requested"] or plan["agents_requested"]):
        if dispatch:
            parts.append(command(steps))
        parts.append(
            "Use spawn_agent once per assigned role with fresh context. Give each a distinct, "
            "self-contained read-only brief with cwd, tools and expected evidence. No edits, "
            "workflow or delegation by helpers. Lead works independently, verifies findings once, "
            "reports gaps and covers failed optional checks. Keep reviews independent. No retry loops."
        )
        for step in steps:
            when = "Now" if step["phase"] == "start" else "After integration"
            parts.append(
                f"{when}, {step['native']} ({step['model']} {step['effort']}). {step['purpose']}"
            )
        if sum(s["phase"] == "after" for s in steps) > 1:
            parts.append("Run post-edit checks sequentially, with the reviewer last.")
    elif team.get("requested") and not steps:
        parts.append("Skip optional delegation. " + team["reason"])
    if plan["independent_review"] and not plan["read_only"]:
        if (
            team.get("solo")
            or not team.get("review_after_integration")
            or not any(
                s["native"] == "reviewer" and s["phase"] == "after" for s in steps
            )
        ):
            parts.append("Report any blocked independent review. Never self-approve.")
        else:
            parts.append(
                "Run t3-check check after edits. Give the reviewer the printed revision. "
                "Only a clean final check may return REVIEW_OK followed by the revision. Reuse the same review "
                "for the verification gate. Never duplicate it on an unchanged revision."
            )
    return " ".join(parts)
