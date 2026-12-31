"""Resolve deliverables before means. Scope context can name a target, never grant permission."""

from intent import matches

REBUILD = (
    r"herbouw(?:d|t|en|dt)?|herbou[w]?en|herb[ou]uw|rebuild(?:ing)?|rebuid|rebiuld|"
    r"bouw .{0,80}(?:opnieuw|vanaf nul)|(?:opnieuw|vanaf nul) (?:op)?bouwen|"
    r"(?:rewrite|re-write|herschrijf|herschrijven|build).{0,75}(?:from scratch|van de grond af|vanaf nul)"
)
WHOLE = r"(?:volledig[e]?|hele?|complete?|entire|whole|full|gehele?) (?:project|repo(?:sitory)?|app(?:lication|licatie)?|platform|codebase|systeem|system)"
MEANS = r"onderzoek\w*|onderz[eo]k|analyseer|analy[sz]e|bekijk|controleer|inspect|investigate|research|check|review"
DEPTH = r"diepgaand\w*|uitgebreid\w*|grondig\w*|thorough\w*|deep\w*|in.depth"


BUILD_ARTIFACT = r"(?:re[ -]?build|herbouw\w*) (?:the |our |my |het |de |een |this |dit )?(?:docker |local |existing |staging |production )?(?:image|container|cache|index|binary|bundle|dependencies|package|artefact|artifact|wheel)s?"


def deliverable(category, parsed):
    """Use only the affirmative edit clauses to resolve competing subject labels."""
    clauses = parsed["change_clauses"]
    if not clauses:
        return category
    change = " ".join(clauses)
    if matches(change, BUILD_ARTIFACT) or matches(
        change,
        r"(?:set up|add|pin|configure|edit|update|enable|disable|create|pas|voeg|maak|wijzig|configureer) .{0,80}(?:dockerfile|github actions|ci[ -]job|workflow|pipeline|deployment)",
    ):
        return "infrastructure"
    if matches(
        change,
        r"^(?:cut|reduce|lower|decrease) .{0,70}(?:latency|allocations|memory|costs?|cpu|load time)",
    ):
        return "performance"
    if matches(change, r"opgesplitst worden|opsplitsen"):
        return "refactor"
    if (
        category in ("documentation", "testing", "review", "research", "discovery")
        and matches(
            clauses[0],
            r"bouw .{0,40}in$|(?:please )?let (?:the |our )?(?:cli|api|service|client|server|app|users?) (?:accept|handle|export|import|save|select|set|configure)|(?:implementeer|implement|bouw|build|create|add|voeg) .{0,75}(?:endpoint|cli|api|module|feature|commando|command|backend|functie|service|app)",
        )
        and not matches(
            clauses[0],
            r"tests?|documentation|docs|handleiding|examples?|voorbeelden?|readme|unit tests?|help page|helptekst|note|guide|manual|docstrings?",
        )
    ):
        return "implementation"
    return category


def enrich(plan, parsed, context):
    text = parsed["text"].casefold()
    write = not plan["read_only"]
    action = parsed["action"]
    rebuild = (
        write
        and any(
            matches(clause, REBUILD) and not matches(clause, BUILD_ARTIFACT)
            for clause in parsed["change_clauses"]
        )
        and not matches(text, rf"(?:don't|do not|geen|niet|no|never) (?:{REBUILD})")
    )
    means = matches(text, MEANS)
    followup = parsed["followup"]
    reference = matches(
        text,
        r"(?:dit|deze|het|this|it|that)(?=\s*(?:$|[.,?!;]|herbouw\w*|opnieuw|volledig|compleet|helemaal|vanaf nul|again|completely|from scratch|nog eens|controleren))",
    )
    prior = context or {}
    inherit = not parsed["restricted"] and (
        action == "confirm" or (reference and (rebuild or followup))
    )
    implicit = (
        parsed.get("implicit_target") and not parsed["restricted"] and not rebuild
    )
    if implicit:
        # A previous broad review does not itself specify the requested fix.
        plan.update(scope="unresolved", project_wide=False, implicit_target=True)
        if prior.get("prior_review"):
            plan["prior_review"] = prior["prior_review"]
        inherit = False
    if inherit:
        if prior.get("scope") == "project":
            plan.update(scope="project", project_wide=True, broad=True)
        if not plan["languages"] and prior.get("language"):
            plan.update(language=prior["language"], languages=[prior["language"]])
    if rebuild:
        if matches(text, WHOLE) or matches(
            text,
            r"(?:herbouw\w*|rebuild) (?:de |het |the )?(?:repo(?:sitory)?|project|codebase)",
        ):
            plan.update(scope="project", project_wide=True)
        elif (
            reference
            and not prior.get("scope")
            and not plan["project_wide"]
            and not matches(
                text,
                r"(?:dit|deze|this) \w*(?:module|file|bestand|component|function|functie|widget|parser)",
            )
        ):
            plan.update(scope="unresolved")
        plan.update(
            category="architecture",
            role="architect",
            risk="high",
            difficult=True,
            broad=True,
            complexity=5,
            context="large",
            estimated_minutes=120,
            routine=False,
        )
    elif (
        write
        and means
        and (
            plan["category"] in {"research", "discovery", "review"}
            or plan["category"] == "testing"
            and matches(
                text,
                r"(?:implement\w*|bouw|build|create|add|voeg) .{0,80}(?:api|backend|frontend|service|module|feature|functie|command|cli)",
            )
        )
    ):
        plan.update(
            category="implementation",
            role="engineer",
            complexity=max(3, plan["complexity"]),
            context="medium",
            estimated_minutes=max(25, plan["estimated_minutes"]),
            routine=False,
        )
        if plan["risk"] == "low":
            plan["risk"] = "moderate"
    if write and means and (plan["project_wide"] or plan["shared"]):
        plan.update(
            risk="high",
            complexity=max(4, plan["complexity"]),
            difficult=True,
            context="large",
            estimated_minutes=max(60, plan["estimated_minutes"]),
        )
    requested_goals = parsed["goals"]
    if (
        write
        and "implement" in requested_goals
        and any(
            g in ("review", "feedback")
            for g in requested_goals[: requested_goals.index("implement")]
        )
    ):
        plan.update(
            feedback_first=True, routine=False, complexity=max(3, plan["complexity"])
        )
        means = True
    if action == "confirm":
        plan["routine"] = True
    primary = "rebuild" if rebuild else plan["category"] if write else action
    if (
        write
        and not rebuild
        and matches(
            text,
            r"(?:implement|implementeer|implementeren) (?:a |the |een |de |het )?(?:new |nieuwe )?(?:frontend|backend|api|feature|service|command|cli|module)",
        )
    ):
        primary = "implementation"
    if primary == "question" and plan["category"] in (
        "review",
        "research",
        "discovery",
    ):
        primary = plan["category"]
    secondary = [
        g
        for g in parsed["goals"]
        if g not in (primary, action, "question", "implement")
    ]
    if write and means and "research" not in secondary:
        secondary.append("research")
    if write and parsed.get("verify"):
        secondary.append("verification")
    if "research" in secondary and matches(text, DEPTH):
        secondary[secondary.index("research")] = "deep research"
    stages = []
    if write:
        if means or rebuild or plan["risk"] == "high":
            stages.append("research")
        if rebuild or plan["shared"] or plan["category"] == "architecture":
            stages.append("design")
        stages.extend(["implementation", "verification"])
    else:
        stages = [primary]
    specialist = [plan["role"]]
    if rebuild:
        specialist.extend(
            ["orchestrator", "researcher", "engineer", "tester", "reviewer"]
        )
    if plan["visual"]:
        specialist.append("frontend")
    if matches(text, "backend|back-end|api"):
        specialist.append("backend")
    if plan["migrating"]:
        specialist.append("database")
    if plan["category"] in ("debugging", "performance"):
        specialist.append(plan["category"])
    specialist.extend(plan["languages"])
    specialist.extend(parsed["agents"])
    plan.update(
        primary_goal=primary,
        secondary_goals=list(dict.fromkeys(secondary)),
        stages=stages,
        specialists=list(dict.fromkeys(specialist)),
        action=action,
        permission="read" if not write else "write",
        restricted=parsed["restricted"],
        allowed_count=len(parsed["paths"]),
        excluded_count=len(parsed["exclusions"]),
        requested_roles=parsed["agents"],
        forbidden_roles=parsed["forbidden_roles"],
        conflict=parsed["conflict"],
        followup=followup,
        execute_attachment=parsed["execute_attachment"],
        scope_source="context"
        if plan.get("project_wide") and prior.get("scope") == "project" and inherit
        else "request",
    )
    return plan
