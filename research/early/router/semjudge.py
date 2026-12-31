"""Pure, non-authoritative challenger. No tool, sandbox or delegation output."""

import math


def choice(prompt, **labels):
    return {"type": "choice", "instructions": prompt, "criteria": labels}


QUESTIONS = {
    "category": choice(
        "Classify the primary end result requested now, including specialized engineering work. Ignore examples, negations and preparatory steps.",
        discovery="locate existing files, definitions or references",
        documentation="produce or improve written guidance",
        research="investigate, explain, compare alternatives",
        implementation="create or change functionality, including a rebuild",
        refactor="restructure code preserving behavior",
        debugging="diagnose or fix a defect",
        testing="create, run or check tests",
        performance="measure or improve speed, cost or memory",
        architecture="design system boundaries or technical structure",
        migration="transition data, schema, versions or platforms",
        review="critique existing work or give feedback",
        visual="UI, user experience, layout or visual design",
        infrastructure="build systems, automation, hosting or deployment",
        integration="connect systems, services, tools or APIs",
    ),
    "scope": choice(
        "How much of the project is in scope?",
        focused="bounded change, one topic, component or unspecified breadth",
        project="entire project, repository, all components or system-wide",
    ),
    "complexity": choice(
        "What is the hardest work required to reach the final goal?",
        trivial="simple fact or lookup",
        routine="clear steps in one area",
        substantial="multiple steps or technical reasoning",
        hard="difficult analysis or coordination",
        systemic="system-wide change with major dependencies",
    ),
    "work": choice(
        "Which implicit supporting work matters most to success?",
        none="direct answer sufficient",
        investigation="trace or reproduce",
        design="resolve dependencies or design tradeoffs",
        compatibility="contracts and data integrity",
        validation="verify behavior and regressions",
        measurement="collect measurements",
    ),
    "expertise": choice(
        "Which expertise is most relevant?",
        general="general engineering",
        frontend="UI or accessibility",
        backend="services or APIs",
        database="storage or schema",
        operations="deployment and reliability",
        quality="testing and review",
        architecture="system design",
        analysis="specialist analysis",
    ),
    "tier": choice(
        "Choose the smallest capable lead for the full task including implicit work.",
        basic="simple lookup or mechanical edit",
        standard="ordinary bounded engineering or explanation",
        advanced="nontrivial reasoning or multi-step implementation",
        expert="high risk, deep reasoning or system-wide coordination",
    ),
}
TIERS = {"basic": "luna", "standard": "terra", "advanced": "sol", "expert": "astra"}


def gate(p):
    if p.get("choice_reason") in ("override", "history") or p.get("mode") != "auto":
        return "preference"
    if p.get("budget_low") or p.get("limited"):
        return "capacity"
    if (
        p.get("followup")
        or p.get("sampled")
        or p.get("execute_attachment")
        or p.get("scope") == "unresolved"
    ):
        return "context"
    if p.get("conflict") or p.get("restricted") or p.get("primary_goal") == "rebuild":
        return "policy"
    if p.get("secondary_goals") or p["complexity"] >= 4 or p.get("difficult"):
        return "depth"
    if p.get("semantic") and p["semantic"] != p["category"]:
        return "disagreement"
    if p["confidence"] < 0.85 or (
        not p.get("signals") and p.get("semantic_score", 0) < 0.70
    ):
        return "uncertain"
    return "settled"


SELECTED = frozenset(("disagreement", "uncertain", "depth"))


def clean(text):
    import policy

    # Decline oversize requests rather than silently dropping a trailing restriction.
    if not text.strip() or len(text.encode()) > 4096:
        return ""
    parsed = policy.parse(text)
    if (
        parsed["execute_attachment"]
        or parsed["text"] == "Review supplied data."
        or len(parsed["text"].encode()) > 1100
    ):
        return ""
    return parsed["text"]


def validate(result):
    if set(result) != set(QUESTIONS) | {"confidence"}:
        raise ValueError("Unexpected advisory fields")
    out = {}
    for key, q in QUESTIONS.items():
        value = result[key]
        prob = result["confidence"][key]
        if (
            value not in q["criteria"]
            or type(prob) not in (int, float)
            or not math.isfinite(prob)
            or not 0 <= prob <= 1
        ):
            raise ValueError("Invalid prediction")
        out[key] = value
    out["confidence"] = {k: result["confidence"][k] for k in QUESTIONS}
    return out


def predict(model, text):
    if not text or len(text.encode()) > 1100:
        raise ValueError("Unsupported input size")
    response = model(text, QUESTIONS)
    answers = response["answers"]
    values = {k: answers[k]["choice"] for k in QUESTIONS}
    confidence = {k: answers[k]["probabilities"][v] for k, v in values.items()}
    return validate(dict(values, confidence=confidence)), int(
        response["usage"]["input_tokens"]
    )


def compare(local, prediction, available):
    """Produce a detached counterfactual, never an executable RoutePlan."""
    r = validate(prediction)
    family = TIERS[r["tier"]]
    result = {}
    for key, source in (
        ("category", "category"),
        ("scope", "scope"),
        ("family", "tier"),
    ):
        proposal = family if source == "tier" else r[source]
        admissible = (key != "family" or family in available) and r["confidence"][
            source
        ] >= 0.70
        result[key] = proposal if admissible else local[key]
    return result
