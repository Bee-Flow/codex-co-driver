"""Standard library inference on a checked, non-executable export."""

import hashlib
import json
import math
import zlib
from collections import Counter
from functools import lru_cache
from pathlib import Path

from ml_runtime import terms

ROOT = Path(__file__).resolve().parent


@lru_cache(maxsize=3)
def load(name):
    if name not in ("base", "student", "action"):
        raise ValueError("Unknown estimator")
    raw = (ROOT / ("compact-" + name + ".z")).read_bytes()
    if (
        hashlib.sha256(raw).hexdigest()
        != json.loads((ROOT / "compact-index.json").read_bytes())[name]
    ):
        raise ValueError("Invalid classifier")
    return json.loads(zlib.decompress(raw))


def features(text):
    text = text[:2048]
    yield from terms(text)
    words = [t[2:] for t in terms(text, "word") if t.startswith("w:")]
    for i, w in enumerate(words[:4]):
        yield "start:" + w
        if not i:
            yield "first:" + w
    if "?" in text:
        yield "question_mark"


def action_features(text):
    import policy

    yield from features(text)
    parsed = policy.parse(text)
    # Structural cues can inform a prediction but never grant access.
    for key in (
        "action",
        "permission",
        "feedback_only",
        "planning",
        "verify",
        "followup",
    ):
        yield from [key + "=" + str(parsed[key])] * 2
    for goal in parsed["goals"]:
        yield "goal:" + goal


def evaluate(text, name):
    m = load(name)
    counts = Counter(action_features(text) if name == "action" else features(text))
    found = [(m["v"][k], n) for k, n in counts.items() if k in m["v"]]
    norm = math.sqrt(sum((coef[0] * n) ** 2 for coef, n in found))
    scores = m["bias"].copy()
    if norm:
        for co, n in found:
            x = co[0] * n / norm
            for i, c in enumerate(co[1:]):
                scores[i] += x * c
    indices = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
    top = scores[indices[0]]
    margin = top - scores[indices[1]]
    a, b, c = m["cal"]
    coverage = len(found) / max(1, len(counts))
    confidence = (
        1 / (1 + math.exp(-max(-40, min(40, a * margin + b * top + c)))) if norm else 0
    )
    return {
        "label": m["labels"][indices[0]],
        "prob": round(confidence, 4),
        "coverage": round(coverage, 4),
        "ood": not norm or coverage < 0.44 or top < m["floor"],
    }


def assess(text, plan, kind="student"):
    a = evaluate(text, kind)
    w = evaluate(text, "action")
    flags = []
    if plan.get("scope") == "unresolved" or plan.get("followup"):
        flags.append("context")
    if a["ood"] or w["ood"]:
        flags.append("unfamiliar")
    if a["label"] != plan["category"] or (w["label"] == "yes") == plan["read_only"]:
        flags.append("disagreement")
    if a["prob"] < 0.8 or w["prob"] < 0.82:
        flags.append("uncertain")
    if plan.get("difficult") or plan["complexity"] >= 4 or plan.get("secondary_goals"):
        flags.append("depth")
    return {"intent": a, "execute": w, "flags": flags}
