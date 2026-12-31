"""Offline search and intent signals. This component grants no permissions."""

import ast, hashlib, json, os, re, sqlite3, types, itertools
from pathlib import Path
from typing import Optional
import torch
import numpy as np
import intent_model as im
import codec

V = Path(__file__).resolve().parents[1]


def read(p):
    return json.loads((V / p).read_text())


def save(p, obj):
    (V / p).write_text(
        json.dumps(obj, allow_nan=False, ensure_ascii=False, indent=2) + "\n"
    )


def verified(name, sha):
    raw = (V / "upstream" / name).read_bytes()
    if hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != sha:
        raise ValueError("Source mismatch: " + name)
    return raw


def methods():
    raw = verified("base.py", "e3f8ae11b8ec8db17694a3d03c0ea1fa2fafcdb0")
    base = next(
        n
        for n in ast.parse(raw).body
        if isinstance(n, ast.ClassDef) and n.name == "BaseEmbedder"
    )
    pool = next(
        n for n in base.body if isinstance(n, ast.FunctionDef) and n.name == "pooling"
    )
    scope = {"torch": torch, "Optional": Optional}
    exec(
        compile(ast.Module(body=[pool], type_ignores=[]), "flag-pooling", "exec"), scope
    )
    raw = verified("eval_utils.py", "9c43a835e7c41aff0eb3272c448f5cbe76bbbd45")
    e = {}
    exec(compile(raw, "longmemeval-retrieval", "exec"), e)
    return scope["pooling"], e["evaluate_retrieval"]


pool, evaluate = methods()
prefix = "Represent this sentence for searching relevant passages: "


class Reader:
    def __init__(self):
        torch.set_num_threads(4)
        base = Path(os.environ["VBA"])
        self.tok = im.tokenizer(base / "tokenizer.json")
        self.w = im.b.base(base / "model.safetensors", "cpu")
        self.h = {}

    def head(self, name):
        if name not in self.h:
            sha = (
                read("run/action.spec.json")["init_sha"]
                if name == "initial"
                else "".join(read("logs/" + name + ".final.json")["sha"])
            )
            fn = V / "model" / (name + ".f16")
            assert im.b.sha(fn) == sha
            self.h[name] = im.from_array(np.fromfile(fn, dtype="<f2"))
        return self.h[name]

    def score(self, mode, triples):
        code = "rank" if mode == "rank" else "action"
        seq = [tuple(codec.encode(self.tok, code, r)) for r in triples]
        order = sorted(dict.fromkeys(seq), key=len)
        z = im.score_rows(self.w, self.head(mode), list(map(list,order)), 48)
        assert np.isfinite(z).all()
        lookup = dict(zip(order, z))
        return np.stack([lookup[x] for x in seq])

    def parity(self, mode):
        data = read("run/" + mode + ".json")["dev"]
        x = [
            r for *_, a, b in itertools.islice(codec.iterate(data), 16) for r in [a, b]
        ]
        actual = self.score(mode, x)[:, 0].reshape(-1, 2)
        ref = np.asarray(read("logs/" + mode + ".final.json")["sample"])
        err = float(abs(actual - ref).max())
        assert err < 0.005, err
        return dict(
            sample_pairs=16,
            max_abs_error=err,
            ordering_agreement=int(
                ((actual[:, 0] > actual[:, 1]) == (ref[:, 0] > ref[:, 1])).sum()
            ),
        )

    @torch.inference_mode()
    def dense(self, documents, query=False):
        items = list(dict.fromkeys(documents))
        ids = [self.tok.encode((prefix if query else "") + s).ids for s in items]
        vectors = []
        for i in range(0, len(ids), 48):
            x, t, m = im.b.inputs(ids[i : i + 48], "cpu")
            h = im.b.features(self.w, im.b.embed(self.w, x, t), m, 0, 12)
            v = pool(types.SimpleNamespace(pooling_method="cls"), h, m)
            vectors.extend(torch.nn.functional.normalize(v, dim=1).numpy())
        return dict(zip(items, vectors))


def desc(scores):
    return sorted(range(len(scores)), key=lambda i: -float(scores[i]))


def reciprocal(a, b, tie=None):
    assert set(a) == set(b)
    sa = {k: 1 / (61 + i) for i, k in enumerate(a)}
    sb = {k: 1 / (61 + i) for i, k in enumerate(b)}
    return sorted(a, key=lambda i: (-sa[i] - sb[i], -tie[i] if tie is not None else 0))


class Search:
    def __init__(self, docs, vectors):
        self.docs = docs
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE VIRTUAL TABLE docs USING fts5(passage)")
        self.db.executemany(
            "INSERT INTO docs(passage) VALUES (?)", ((t,) for t in docs)
        )
        self.vectors = np.stack([vectors[t] for t in docs])

    def first(self, q, qv):
        terms = list(dict.fromkeys(re.findall(r"[a-z0-9]+", q.lower())))
        lex = np.zeros(len(self.docs))
        if terms:
            for i, s in self.db.execute(
                "SELECT rowid, bm25(docs) FROM docs WHERE docs MATCH ?",
                (" OR ".join('"' + x + '"' for x in terms),),
            ):
                lex[i - 1] = -s
        a, b = desc(lex), desc(self.vectors @ qv)
        return dict(
            latest=list(reversed(range(len(a)))), bm25=a, bge=b, rrf=reciprocal(a, b)
        )

    def close(self):
        self.db.close()


def rerank(first, margins):
    base = first["rrf"][:4]
    scores = dict(zip(base, map(float, margins)))
    neural = sorted(base, key=lambda k: -scores[k])
    return dict(first, neural=neural, full=reciprocal(base, neural, scores))


def recall(order, truth, n, k):
    val = evaluate(order, [truth], list(range(n)), k=k)[0]
    assert val == int(truth in order[:k])
    return int(val)
