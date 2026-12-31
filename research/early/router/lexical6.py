"""Portable inference over a reviewed concept vocabulary. Never owns policy."""

import hashlib
import json
import math
import re
import unicodedata
import zlib
from collections import Counter
from functools import lru_cache
from pathlib import Path


def tokens(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())


def features(text):
    ws = tokens(text[:2800])
    for i, w in enumerate(ws):
        yield "w:" + w
        if i:
            yield "b:" + ws[i - 1] + " " + w
        if len(w) >= 4:
            s = " " + w + " "
            for n in (3, 4):
                for j in range(len(s) - n + 1):
                    yield "c:" + s[j : j + n]


@lru_cache(maxsize=1)
def model():
    data = Path(__file__).with_name("concept6.z").read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Concept export mismatch")
    return json.loads(zlib.decompress(data))


def infer(text):
    try:
        m = model()
        counts = Counter(features(text))
        score = [0.0] * len(m["labels"])
        norm = 0
        known = 0
        for feature, count in counts.items():
            entry = m["v"].get(feature)
            if entry is None:
                continue
            known += 1
            x = entry[0] * (1 + math.log(count))
            norm += x * x
            for i, c in entry[1]:
                score[i] += x * c
        if not norm:
            return None
        index = sorted(range(len(score)), key=score.__getitem__, reverse=True)
        a, b = index[:2]
        s = score[a] / math.sqrt(norm)
        margin = (score[a] - score[b]) / math.sqrt(norm)
        coverage = known / max(1, len(counts))
        ax, bx, cx, d = m["cal"]
        p = 1 / (
            1 + math.exp(-max(-30, min(30, ax * s + bx * margin + cx * coverage + d)))
        )
        return {
            "intent": m["labels"][a],
            "confidence": round(p, 3),
            "margin": round(margin, 3),
            "score": round(s, 3),
            "ood": coverage < 0.15 or s < 0.035,
        }
    except (ValueError, OSError, zlib.error, KeyError, TypeError):
        return None


SHA = "ec193a9aa499a73de043b06c3ce8975b4e12f1757b59119373ede729386d5286"
