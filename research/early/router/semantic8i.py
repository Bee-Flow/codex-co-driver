"""Air-gapped feature worker. Receives only text, previous wording and failure state."""

import sys, json, time, re
from pathlib import Path
import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer

ROOT = Path(__file__).resolve().parent
LEX = HashingVectorizer(
    analyzer="char_wb", ngram_range=(3, 5), n_features=4096, alternate_sign=True
)
MASK = re.compile(
    r"```.*?(?:```|$)|`[^`]*`|“[^”]*”|\"[^\"]*\"|(?<!\w)'[^']*'(?!\w)|(?<!\w)(?:[\w.-]+/)*[\w.-]+\.[a-zA-Z]{1,10}\b",
    re.S,
)


def clean(t):
    return " ".join(MASK.sub(" [object] ", t).split())


def normalize(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-8)


def init(path):
    global encoder, tokenizer, torch
    import torch
    from transformers import AutoTokenizer, AutoModelForSequenceClassification

    torch.set_num_threads(3)
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    encoder = AutoModelForSequenceClassification.from_pretrained(
        path, local_files_only=True
    ).eval()
    assert (
        encoder.config.hidden_size == 768
        and encoder.config.num_labels == 3
        and encoder.config.model_type == "xlm-roberta"
    )


def chunk(text):
    x = tokenizer(text, return_tensors="pt", truncation=False)
    with torch.inference_mode():
        y = encoder(**x, output_hidden_states=True)
        z = (
            torch.cat(
                [y.hidden_states[i][0, 1:-1].mean(0) for i in (6, 10)]
                + [y.hidden_states[-1][0, 0]]
            )
            if x.input_ids.shape[1] > 2
            else torch.zeros(2304)
        )
        return z.numpy(), y.logits[0].tolist()


def embed(text):
    ids = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)[
        "offset_mapping"
    ]
    if len(ids) <= 126:
        return chunk(text)
    start = 0
    parts = []
    while start < len(ids):
        end = min(start + 112, len(ids))
        if end < len(ids):
            end = next(
                (
                    k
                    for k in range(end, start + 65, -1)
                    if text[ids[k - 1][1] - 1] in ".!?,;:"
                ),
                end,
            )
        parts.append(chunk(text[ids[start][0] : ids[end - 1][1]]))
        if end == len(ids):
            break
        start = end - 16
    return np.mean([p[0] for p in parts], 0), np.mean([p[1] for p in parts], 0).tolist()


def features(rows, arm, centers=None):
    text = [clean(r[0]) for r in rows]
    blocks = []
    if arm in ("lex", "hybrid"):
        blocks.append(
            LEX.transform(text).toarray().astype("float32")
            * (0.60 if arm == "hybrid" else 1)
        )
    means = {}
    if arm != "lex":
        for j, weight in enumerate([1.0, 0.85, 0.35]):
            a = np.array([r[3][j * 768 : (j + 1) * 768] for r in rows])
            means[str(j)] = a.mean(0) if centers is None else centers["m" + str(j)]
            blocks.append(normalize(a - means[str(j)]) * weight)
    if arm in ("hybrid", "off"):
        # Prior wording is a separate channel. Never concatenate its directives.
        prev = np.array(
            [
                normalize(r[4][:768] - means["0"])
                if r[4] is not None
                else np.zeros(768)
                for r in rows
            ]
        )
        blocks.extend(
            [prev * 0.48, np.array([[bool(r[1]) * 0.16, r[2] * 0.38] for r in rows])]
        )
    return normalize(np.hstack(blocks)).astype("float32"), means


def softmax(z):
    p = np.exp(z - z.max(axis=-1, keepdims=True))
    return p / p.sum(axis=-1, keepdims=True)


def score(model, x):
    d = {}
    for name in (
        "goal",
        "level",
        "scope",
        "impact",
        "depth",
        "interaction",
        "disruption",
        "continuity",
    ):
        z = x @ model[name + "W"].T + model[name + "B"]
        prob = softmax(z / model[name + "T"])[0]
        best = prob.argmax()
        d[name] = str(model[name + "L"][best])
        d[name + "_p"] = float(prob[best])
        d[name + "_entropy"] = float(-sum(prob * np.log(np.maximum(prob, 1e-10))))
        if name == "level":
            d["distribution"] = dict(zip(model[name + "L"].tolist(), prob.tolist()))
    sim = float((x @ model["examples"].T).max())
    d.update(similarity=sim, unfamiliar=sim < float(model["bound"]))
    return d


def serve():
    arm = sys.stdin.readline().strip()
    if arm != "lex":
        init("/weights")
    with np.load(ROOT / (arm + ".npz"), allow_pickle=False) as ck:
        model = {k: ck[k] for k in ck.files}
    print("ready", flush=True)
    prior = None
    for line in sys.stdin:
        text, history, failed = json.loads(line)
        start = time.perf_counter()
        try:
            t = clean(text)
            z, logits = embed(t) if arm != "lex" else (None, [])
            prev = None
            if history and arm in ("hybrid", "off"):
                h = clean(history)
                prev = prior[1] if prior and prior[0] == h else embed(h)[0]
            prior = (t, z)
            x, _ = features([(text, history, failed, z, prev)], arm, model)
            d = score(model, x)
            d.update(arm=arm, logits=logits, ms=(time.perf_counter() - start) * 1000)
            print(json.dumps(d, allow_nan=False), flush=True)
        except Exception as e:
            print(json.dumps(dict(error=type(e).__name__)), flush=True)


if __name__ == "__main__":
    serve()
