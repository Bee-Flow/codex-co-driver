"""Small low-rank query/value adaptations of BGE-small-en-v1.5.
Input is an ordered, user-scoped record. No role, task or category label enters the feature sequence.
"""

from pathlib import Path
import math, json, hashlib
import torch
import numpy as np
from torch.nn import functional as F
import net8s as b

BASE_SHA = b.BASE_SHA
TOK_SHA = "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"
RANK = 4
LAYERS = tuple(range(3, 12))
LIMIT = 384
ALPHA = 2.0
CATS = ("condition", "reversal", "quotation", "scope", "direct", "continuation")


def init(dev):
    heads = {}
    for i in LAYERS:
        for name in ("query", "value"):
            name = f"encoder.layer.{i}.attention.self.{name}.weight"
            heads[name + ".A"] = torch.randn(RANK, 384, device=dev) * 0.024
            heads[name + ".B"] = torch.zeros(384, RANK, device=dev)
    heads["out.weight"] = torch.randn(1 + len(CATS), 384, device=dev) * 0.014
    heads["out.bias"] = torch.zeros(1 + len(CATS), device=dev)
    return {k: v.requires_grad_() for k, v in heads.items()}


def combine(w, p):
    d = dict(w)
    for k in p:
        if k.endswith(".A"):
            j = k[:-2]
            d[j] = w[j] + (p[j + ".B"] @ p[k]) * ALPHA
    return d


def forward(w, p, ids, parts, training=False):
    m = ids.ne(0)
    # Final three roles are separated in text. Segment one is the latest user utterance.
    with torch.no_grad():
        h = b.features(w, b.embed(w, ids, parts), m, 0, LAYERS[0])
    z = b.features(combine(w, p), h, m, LAYERS[0], 12)
    v = F.normalize(z[:, 0].float(), dim=1) * math.sqrt(384)
    return F.linear(
        F.dropout(v, 0.10, training), p["out.weight"], p["out.bias"]
    ).float()


def arr(p):
    return np.concatenate(
        [t.detach().float().cpu().numpy().reshape(-1) for t in p.values()]
    ).astype("<f2")


def from_array(a, dev="cpu"):
    params = init(dev)
    i = 0
    for name, value in params.items():
        end = i + value.numel()
        params[name] = torch.tensor(a[i:end].astype("float32"), device=dev).reshape(
            value.shape
        )
        i = end
    assert len(a) == i and np.isfinite(a).all()
    return params


def tokenizer(path):
    from tokenizers import Tokenizer

    assert b.sha(path) == TOK_SHA
    tok = Tokenizer.from_file(str(path))
    tok.no_padding()
    tok.no_truncation()
    return tok


def encode(tok, row):
    prior, fact, current = row
    one = tok.encode(
        "Previous user: " + prior + "\nObserved: " + fact, "User now: " + current
    ).ids
    if len(one) > LIMIT or one.count(102) != 2 or one[0] != 101:
        raise ValueError("unsupported user input")
    return one


def encoded_batch(rows, dev):
    ids, parts, _ = b.inputs(rows, dev)
    return ids, parts


@torch.inference_mode()
def score_rows(w, p, rows, batch=64):
    dev = p["out.bias"].device
    return (
        torch.cat(
            [
                forward(w, p, *encoded_batch(rows[i : i + batch], dev))
                for i in range(0, len(rows), batch)
            ]
        )
        .cpu()
        .numpy()
    )
