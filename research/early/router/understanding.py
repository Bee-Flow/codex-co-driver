"""A bounded semantic proposal, separate from permissions and the execution plan."""

import math

import semjudge

# Shared label vocabulary. No examples from acceptance data.
Q = {
    "intent": semjudge.choice(
        "Primary end result now, ignoring examples, negations and preparatory steps.",
        discovery="locate existing things",
        research="explain, investigate, compare",
        review="critique existing work",
        implementation="build or change functionality",
        refactor="restructure preserving behavior",
        debugging="diagnose or fix defects",
        testing="tests or QA",
        performance="speed or resource efficiency",
        architecture="technical structure and boundaries",
        migration="transition versions, data or schema",
        infrastructure="CI, hosting, deployment setup",
        integration="connect services or tools",
        visual="interface, interaction or appearance",
        documentation="technical guidance",
        writing="compose or edit prose",
        translation="translate or localize",
        data="analyze or transform data",
        operations="perform an operational procedure",
        planning="produce a roadmap or plan",
        other="none fits",
    ),
    "scope": semjudge.choice(
        "Requested breadth?",
        focused="one area or unspecified",
        project="entire project or system-wide",
    ),
    "execute": semjudge.choice(
        "Does the user request changes to files now, including implied edits?",
        yes="create, modify or delete",
        no="answer, advice, read, run only, example or prohibited",
    ),
    "complexity": semjudge.choice(
        "Full workload including dependencies, uncertainty and verification?",
        trivial="lookup",
        routine="clear bounded change",
        substantial="multi-step",
        hard="difficult or cross-component",
        systemic="system-wide transformation",
    ),
    "family": semjudge.choice(
        "Smallest suitable lead for the entire job?",
        luna="simple or mechanical",
        terra="bounded routine",
        sol="substantial engineering",
        astra="deep or high risk",
    ),
    "team": semjudge.choice(
        "Would independent specialists add enough value? Respect restrictions.",
        solo="one lead",
        team="parallel or independent review",
    ),
}
FIELDS = tuple(Q)
LEVELS = tuple(Q["complexity"]["criteria"])
LABELS = tuple(Q["intent"]["criteria"])


def validate(answer):
    if set(answer) != set(FIELDS) | {"scores"} or set(answer["scores"]) != set(FIELDS):
        raise ValueError("Non-semantic fields")
    clean = {"scores": {}}
    for key in FIELDS:
        label = answer[key]
        p = answer["scores"][key]
        if (
            label not in Q[key]["criteria"]
            or type(p) not in (int, float)
            or not math.isfinite(p)
            or not 0 <= p <= 1
        ):
            raise ValueError("Unknown observation")
        clean[key] = label
        clean["scores"][key] = p
    return clean


def clean(text):
    import policy

    if not text.strip() or len(text.encode()) > 4096:
        return ""
    parsed = policy.parse(text)
    if (
        parsed["text"] == "Review supplied data."
        or parsed["execute_attachment"]
        or len(parsed["text"].encode()) > 1600
    ):
        return ""
    return parsed["text"]
