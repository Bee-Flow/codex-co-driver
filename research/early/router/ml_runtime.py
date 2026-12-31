"""Small, read-only TF-IDF inference. Never grants authority, stores requests or imports a training dependency."""

import hashlib
import json
import math
import re
import struct
import zlib
from collections import Counter
from functools import lru_cache
from pathlib import Path

BASE = Path(__file__).resolve().parent
MODELS = BASE / "ml_models"
WEAK = 0.50
STRONG = 0.80
LABELS = frozenset(
    [
        "discovery",
        "documentation",
        "research",
        "implementation",
        "refactor",
        "debugging",
        "testing",
        "performance",
        "architecture",
        "migration",
        "review",
        "visual",
        "infrastructure",
        "integration",
    ]
)


def terms(text: str, kind: str = "combined"):
    if len(text) > 4096:
        text = text[:3072] + " " + text[-1024:]
    words = re.findall(r"[^\W_]+", text.casefold())
    if kind != "char":
        for i, word in enumerate(words):
            yield "w:" + word
            if i:
                yield "b:" + words[i - 1] + " " + word
    if kind != "word":
        for word in words:
            padded = " " + word + " "
            for n in (3, 4):
                for i in range(len(padded) - n + 1):
                    yield "c:" + padded[i : i + n]


def score(model: dict, text: str):
    """Match TfidfVectorizer and two linear decision functions using only known features."""
    weights = model["weights"]
    features = Counter(terms(text, model["kind"]))
    matched = [
        (weights[key], count) for key, count in features.items() if key in weights
    ]
    norm = math.sqrt(sum((row[0] * count) ** 2 for row, count in matched))
    if not norm:
        return None, 0.0, None
    labels = model["labels"]
    scores = [0.0] * (len(labels) + 1)
    for row, count in matched:
        value = row[0] * count / norm
        for i, weight in enumerate(row[1:]):
            scores[i] += weight * value
    language = "nl" if scores.pop() > 0 else "en"
    top, second = sorted(range(len(labels)), key=scores.__getitem__, reverse=True)[:2]
    return labels[top], scores[top] - scores[second], language


def infer(model: dict, text: str):
    label, margin, language = score(model, text)
    slope, offset = model["sigmoid"]
    confidence = 1 / (1 + math.exp(-(slope * margin + offset))) if label else 0
    if label is not None and label not in LABELS or not math.isfinite(confidence):
        raise ValueError("Invalid prediction")
    return {"intent": label, "confidence": round(confidence, 4), "language": language}


@lru_cache(maxsize=2)
def load(directory: Path, version: str):
    if not re.fullmatch(r"[a-f0-9]{16}", version):
        raise ValueError("Invalid model reference")
    packed = (directory / (version + ".z")).read_bytes()
    if hashlib.sha256(packed).hexdigest()[:16] != version:
        raise ValueError("Model checksum failed")
    header, data = zlib.decompress(packed).split(b"\n", 1)
    model = json.loads(header)
    if model["format"] != 2 or set(model["labels"]) != LABELS:
        raise ValueError("Incompatible classifier")
    model["weights"] = dict(
        zip(model.pop("features"), struct.iter_unpack("<16f", data), strict=True)
    )
    return model


def predict(text: str) -> dict:
    """Follow an atomically replaced manifest, preserving the legacy selector on every failure."""
    try:
        state = json.loads((MODELS / "state.json").read_bytes())
        version = state.get("active") or state["candidate"]
        result = infer(load(MODELS, version), text)
        return {**result, "version": version, "active": state.get("active") == version}
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        ArithmeticError,
        struct.error,
        zlib.error,
    ):
        return {
            "intent": None,
            "confidence": 0.0,
            "language": None,
            "version": "unavailable",
            "active": False,
        }
