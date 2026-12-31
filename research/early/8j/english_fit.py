import sys, ast

sys.path[:0] = ["J1/router", ".", "deps"]
from partitions import examples
import english as e
from semantic8i import softmax
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

axes = ast.literal_eval(
    next(
        i.value
        for i in ast.parse(open("fit.py").read()).body
        if isinstance(i, ast.Assign) and getattr(i.targets[0], "id", None) == "axes"
    )
)
e.init("bge")
train, cal, val = [examples(p) for p in ["train", "cal", "val"]]
center = np.load("frozen.npy").mean(0)
a = len(train)
b = a + len(cal)
rows = train + cal + val
x = np.stack([e.features(t, h, f, center)[0] for _, _, t, h, f in rows])
assert np.allclose(x[:a, :384], e.normalize(np.load("frozen.npy") - center), atol=2e-5)
params = dict(
    center=center, examples=x[:a], bound=np.quantile((x[a:b] @ x[:a].T).max(1), 0.1)
)
for name in ["goal", "level", *axes]:
    y = np.array(
        [
            r[0]
            if name == "goal"
            else r[1]
            if name == "level"
            else "yes"
            if i + 1 in axes[name]
            else "no"
            for i, r in enumerate(rows)
        ]
    )
    size = 384 if name == "goal" else x.shape[1]
    clf = LogisticRegression(C=8, class_weight="balanced", max_iter=600).fit(
        x[:a, :size], y[:a]
    )
    w = np.pad(clf.coef_, ((0, 0), (0, x.shape[1] - size)))
    bias = clf.intercept_
    if len(bias) == 1:
        w = np.vstack([np.zeros_like(w), w])
        bias = np.r_[0, bias]
    q = x @ w.T + bias
    temp = 1
    if name in ["goal", "level"]:
        temp = min(
            [0.35, 0.5, 0.75, 1, 1.5, 2],
            key=lambda t: log_loss(y[a:b], softmax(q[a:b] / t), labels=clf.classes_),
        )
        p = softmax(q[b:] / temp)
        hit = clf.classes_[p.argmax(1)] == y[b:]
        print(name, temp, hit.sum(), len(hit), log_loss(y[b:], p, labels=clf.classes_))
        for cutoff in [0.5, 0.7, 0.85]:
            mask = p.max(1) >= cutoff
            print(cutoff, hit[mask].sum(), mask.sum())
    params.update(
        {name + "W": w, name + "B": bias, name + "T": temp, name + "L": clf.classes_}
    )
np.savez_compressed("J1/router/en.npz", **params)
