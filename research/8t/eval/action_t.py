"""Small local action estimate. Host authority always dominates this score."""

from functools import lru_cache
import math, json
import numpy as np
from predictor8s import assets, s, X8


@lru_cache(maxsize=1)
def model():
    tok, w, _, W, B, lt, _ = assets()
    path = X8 / "assets/action.safetensors"
    info = json.loads((X8 / "assets/action.json").read_text())
    assert s.sha(path) == info["sha"]
    # Preserve the numeric parity guard. The independent CPU refit must use its own
    # calibration on parity failure and be evaluated as a separate candidate.
    same = info["drift"] < 0.01
    if not same:
        refit = info["cpu"]
        if not (
            refit["known"][0] >= 9
            and refit["known"][1] == 0
            and refit["epoch"] == info["gpu"]["epoch"]
        ):
            raise ValueError("failed independent CPU qualification")
    cut = info["gpu" if same else "cpu"]["cut"]
    return tok, w, w | s.load_file(path), W, B, lt, cut


@lru_cache(maxsize=1)
def cleanup():
    info = json.loads((X8 / "assets/cleanup.json").read_text())
    assert len(info["weights"]) == 384 and info["selected"]["holds"] == 0
    return np.array(info["weights"]), info["bias"] - info["selected"]["cut"]


def estimate(text, goal="", last="", supplement=False):
    tok, w, t, W, B, lt, cut = model()
    lines = [text] + ([goal, last] if goal and last else [])
    seq = [tok.encode(z).ids for z in lines]
    if not all(z.strip() for z in lines) or any(
        len(z) > 128 or z.count(102) != 1 for z in seq
    ):
        raise ValueError("scope")
    with s.torch.inference_mode():
        ids, tt, m = s.inputs(seq, "cpu")
        x = s.features(w, s.embed(w, ids, tt), m, 0, 10)
        v = s.vectors(w, x, m).numpy()
        a = float(s.estimate(t, x[:1], m[:1])[0]) - cut
        old = float(v[0] @ W[1] + B[1])
        scope = (
            float((v[-1] - 0.25 * v[1]) @ W[0] + B[0]) - lt if len(seq) == 3 else 0.0
        )
        delta = float((v[0] - v[1]) @ W[0]) if len(seq) == 3 else 0.0
    if not all(map(math.isfinite, (a, old, scope, delta))):
        raise ValueError("nonfinite")
    if supplement:
        coef, bias = cleanup()
        additional = float(v[0] @ coef + bias)
        if not math.isfinite(additional):
            raise ValueError("invalid score")
        a = max(a, additional)
    return dict(action=a, legacy=old, scope=scope, delta=delta)
