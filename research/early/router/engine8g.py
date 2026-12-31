"""Goal evidence only. No model prediction is an execution instruction."""

import json
import re
from dataclasses import replace
from pathlib import Path

import clauses8f
import semantic8f


def features(text):
    words = re.findall(r"\w+", text.casefold())[:14]
    return frozenset(
        (i == 0, w[j : j + 3])
        for i, word in enumerate(words)
        for w in ["^" + word[:48] + "$"]
        for j in range(len(w) - 2)
    )


TRAIN = [
    (features(t), k)
    for t, k in json.loads(
        Path(__file__).with_name("prototypes8g.json").read_text()
    ).items()
]


def predict(text):
    x = features(text)
    scores = {}
    for y, k in TRAIN:
        scores[k] = max(scores.get(k, 0), 2 * len(x & y) / (len(x) + len(y)))
    first, second, *_ = sorted(scores, key=scores.__getitem__, reverse=True)
    return first, scores[first], scores[first] - scores[second]


STRUCTURE = re.compile(
    r"\b(?:refact\w*|refator|refcator|spaghetticode|minder spaghetti|extract .{1,40} from|(?:splits|split|ontkoppel|decouple|isoleer|isolate|consolidate|bundel|scheid|separate) .{0,55}(?:code|logic|logica|functie|function|class|module|component|method|methode)\w*|herstructur\w*|herstructureer|restructur\w*|modulari[sz]\w*|ontwar|untangle|deduplic\w*|ontdubbel|decompose|herverkavel|extract (?:a |the )?(?:helper|method|function|class)|(?:without (?:changing|altering) (?:its |the )?(?:behavio[u]?r|output)|zonder (?:het )?(?:gedrag|de werking|de uitvoer) (?:te wijzigen|te veranderen)|zonder gedragswijziging))\b"
)
POST = re.compile(
    r"\b(?:onafhankelijk (?:laten )?(?:nakijken|controleren|beoordelen|reviewen)|independently (?:reviewed|checked|verified|assessed)|(?:reviewed|checked) independently|independent (?:review|check|assessment)|onafhankelijke (?:review|controle|beoordeling)|second pair of eyes|tweede paar ogen)\b"
)
STOP = re.compile(
    r"\b(?:handen (?:thuis|af)|blijf (?:overal |er )?af|laat alles (?:staan|zoals het is|ongemoeid)|wijzig niks|schrijf niets weg|hands off|touch nothing|leave everything as is|no writing|keep everything unchanged|permission (?:is )?rescinded)\b"
)
READ = re.compile(
    r"^(?:(?:kun je|kan je|please|graag|wil je|could you|would you) )?(?P<verb>graag (?:je|jouw) oordeel|i.d like your critique|loop .+ na|geef feedback op|critique|assess|evaluate|beoordeel|review|what does|why does|hoe werkt|licht .+ toe|leg uit|explain|test|run the tests|draai de tests|zoek uit|track down|achterhaal|find out|trace|investigate|onderzoek)\b"
)


def analyse(req, p, goals, context):
    rows = list(req.segments)
    clean = " ".join(s.text for s in rows)
    if STOP.search(clean):
        req = replace(req, veto="prohibited")
    for s in rows:
        body = clauses8f.predicate(s.text)
        old = goals[s.index]
        if (
            s.kind == "exclude"
            or old in semantic8f.RESPOND
            and s.kind not in ("unknown", "change")
        ):
            continue
        if clauses8f.ARTIFACT.search(body):
            goals[s.index] = "prompt"
        elif STRUCTURE.search(body) and not clauses8f.read_goal(body):
            goals[s.index] = "refactor"
        elif old in ("change", "unknown"):
            if re.match(
                r"^(?:fxi|fiz|repar+eer|krijg .+ weer|(?:get|make) .+ (?:working|work) again)\b",
                body,
            ):
                goals[s.index] = "fix"
                continue
            if re.match(
                r"^(?:(?:geef|give) .+ (?:meer|minder|more|less)|(?:de|het) .+ mag |make (?:the|this) .+ (?:more|less))",
                body,
            ):
                goals[s.index] = "change"
                continue
            label, score, gap = predict(body)
            if (
                score >= 0.32
                and gap >= 0.14
                and (old == "unknown" or label in semantic8f.EDIT)
            ):
                goals[s.index] = label
    if (
        len(rows) == 1
        and not req.veto
        and not rows[0].positive
        and not p["has_data"]
        and not req.desired
    ):
        m = READ.match(rows[0].text)
        if m:
            verb = m["verb"]
            goal = (
                "review"
                if verb.startswith(
                    (
                        "graag",
                        "i'd",
                        "loop",
                        "geef",
                        "critique",
                        "assess",
                        "evaluate",
                        "beoordeel",
                        "review",
                    )
                )
                else "test"
                if verb.startswith(("test", "run", "draai"))
                else "research"
                if verb.startswith(
                    (
                        "track",
                        "achterhaal",
                        "zoek",
                        "find",
                        "trace",
                        "investigate",
                        "onderzoek",
                    )
                )
                else "explain"
            )
            goals[0] = goal
            rows[0] = replace(
                rows[0],
                kind="answer" if goal in ("review", "explain") else "research",
                actor="agent",
            )
            req = replace(req, desired=False, ambiguity=False)
            p = dict(p, read_goal8f=goal)
    return replace(req, segments=tuple(rows)), p


def review(text):
    return bool(
        POST.search(text)
        and not re.search(
            r"\b(?:no|geen|niet|without|zonder|skip|don't|do not|unless|tenzij|optionally|eventueel)\b.{0,45}"
            + POST.pattern,
            text,
        )
    )


def project(intent, req, context):
    rows = intent["actions8f"]
    d = intent["decision8c"]
    first = d["primary"]
    text = " ".join(s.text for s in req.segments)
    history = (context or {}).get("history") or []
    mode = "new"
    for k, pattern in [
        ("new", r"new task|andere taak|nieuwe opdracht"),
        ("correction", r"nee|no|instead|ik bedoel|correction"),
        ("resume", r"resume|continue|hervat|ga verder"),
        ("followup", r"and|en|now|nu|doe dat|do it|what about|hoe zit"),
    ]:
        if re.match("(?:" + pattern + r")\b", req.original.strip().casefold()):
            mode = k
            break
    if (
        history
        and mode in ("followup", "resume")
        and rows[first]["goal"] == "unknown"
        and re.fullmatch(r"(?:resume|continue|hervat|ga verder)", text)
        and isinstance(history[-1], str)
    ):
        prior = clauses8f.read_goal(clauses8f.predicate(history[-1].lower()))
        if prior:
            rows[first]["goal"] = prior
    for a in rows:
        if a["object_span"] is None:
            a["object_span"] = a["result_span"]
        a["review_after"] = a["review_after"] if a["goal"] in semantic8f.EDIT else 0
    if intent["delegation8f"]["after"] and (
        not intent["read_only"] or d.get("desired")
    ):
        rows[first]["review_after"] = intent["delegation8f"]["after"]
        for a, s in zip(rows, req.segments):
            if a["index"] > first and (POST.search(s.text) or a["goal"] == "review"):
                a.update(
                    goal="review",
                    action="verify",
                    actor="agent",
                    executor="reviewer",
                    depends=(first,),
                    moment="later",
                    condition="after-implementation",
                    permitted=False,
                    consent_required=False,
                )
    intent["interpretation8g"] = {
        "turn": mode,
        "goal": rows[first]["goal"],
        "next": d["next"],
        "primary": first,
    }


def relevant(text, context):
    """Previous wording may resolve one reference, never grant permission."""
    if not context:
        return context
    if re.match(
        r"^(?:new task|different task|andere taak|nieuwe opdracht|nieuwe taak)\b",
        text.strip(),
        re.IGNORECASE,
    ):
        return None
    data = context.copy()
    history = data.pop("history", None)
    if isinstance(history, list) and history and isinstance(history[-1], str):
        data["history"] = history[-1:]
    if re.match(
        r"^(?:correction|instead|ik bedoel|nee,|no,)", text.strip(), re.IGNORECASE
    ):
        for key in ("history", "category", "scope"):
            data.pop(key, None)
    return data


def prepare(intent):
    """Bind the primary action and obligations before assignment."""
    import schema8g

    actions = intent["actions8f"]
    schema8g.validate(actions)
    summary = intent["interpretation8g"]
    primary = actions[summary["primary"]]
    if (
        primary["goal"] != summary["goal"]
        or summary["next"] != intent["decision8c"]["next"]
    ):
        raise ValueError("Inconsistent action chain")
    if any(a["review_after"] for a in actions) and not intent["read_only"]:
        intent["feedback_after"] = True
