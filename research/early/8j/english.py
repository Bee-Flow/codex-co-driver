"""One frozen embedding space. Prior wording is only a difficulty feature."""

import sys, json, time

if __name__ == "__main__":
    sys.path[:0] = ["/deps", "/router"]
import numpy as np
from sentence_transformers import SentenceTransformer
from semantic8i import clean, normalize, score
from functools import lru_cache


def init(path):
    global model
    model = SentenceTransformer(path, local_files_only=True, device="cpu")


@lru_cache(maxsize=2)
def vector(t):
    t = clean(t)
    tok = model.tokenizer
    offsets = tok(
        t, add_special_tokens=False, return_offsets_mapping=True, verbose=False
    )["offset_mapping"]
    chunks = []
    i = 0
    while i < len(offsets):
        end = min(i + 112, len(offsets))
        if end < len(offsets):
            end = next(
                (
                    k
                    for k in range(end, i + 65, -1)
                    if t[offsets[k - 1][1] - 1] in ".?!;:,"
                ),
                end,
            )
        chunks.append(t[offsets[i][0] : offsets[end - 1][1]])
        if end == len(offsets):
            break
        i = end - 16
    z = model.encode(chunks or [""], normalize_embeddings=True, show_progress_bar=False)
    return z.mean(0), len(z)


def features(t, h, f, center):
    v, n = vector(t)
    x = normalize(v - center)
    prev = normalize(vector(h)[0] - center) if h else np.zeros_like(x)
    return np.r_[x, prev * 0.48, float(bool(h)) * 0.16, float(f) * 0.38].astype(
        "float32"
    ), n


if __name__ == "__main__":
    init("/bge")
    with np.load("/router/en.npz", allow_pickle=False) as ck:
        params = dict(ck)
    print("ready", flush=True)
    for line in sys.stdin:
        start = time.monotonic()
        x, n = features(*json.loads(line), params["center"])
        d = score(params, x[None, :])
        d.update(arm="en", segments=n, ms=1000 * (time.monotonic() - start))
        print(json.dumps(d, allow_nan=False), flush=True)
