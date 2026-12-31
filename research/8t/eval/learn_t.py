"""Project-disjoint fitting for labels. Do not interpret outputs as execution success."""

import sys, json

sys.path.insert(0, ".")
from timeline_t import scenarios, conditions, replay, Record, ROOT
from transition_t import features
from sklearn.linear_model import LogisticRegression
from shared import init_eval
import numpy as np

init_eval()
w = Record()
rows = []
try:
    for i, r in enumerate(scenarios("dev")):
        for which, p, q in conditions(r):
            host, a = replay(r, which, p)
            steps = {}
            row = features(a, host.states[a.task], w, steps, True, True)
            rows.append(
                dict(
                    x=row,
                    y=int(p != q),
                    project=r[1],
                    valid=bool((i // 8) % 2),
                    steps=steps,
                )
            )
        if (i + 1) % 8 == 0:
            print("families", i + 1, "calls", w.livecalls, flush=True)
finally:
    w.close()
(ROOT / "logs/dev_features.json").write_text(json.dumps(rows))
text = ["scope", "delta", "action", "astra"]
progress = [
    "failed",
    "last_code",
    "advance",
    "blocked",
    "repeat",
    "edge",
    "conflict",
    "cleared",
    "pending",
    "released",
]
arms = {
    "Ttext": text,
    "Tlast": text + ["last_code", "failed", "blocked", "advance"],
    "Tstep": text + ["turns"],
    "Tbasic": text + progress,
    "Tfull": text + progress + ["raw", "context", "stage"],
    "TnoR": text + progress + ["stage"],
    "TnoW": text + progress + ["raw", "context"],
    "Tevidence": progress + ["astra"],
}
models = {}
for arm, keys in arms.items():
    X = np.array([[r["x"][k] for k in keys] for r in rows])
    y = np.array([r["y"] for r in rows])
    v = np.array([r["valid"] for r in rows])
    mu = X[~v].mean(0)
    sd = X[~v].std(0).clip(0.25)
    Z = (X - mu) / sd
    fits = []
    for c in [0.1, 1.0, 10.0]:
        clf = LogisticRegression(C=c, random_state=8).fit(Z[~v], y[~v])
        pred = clf.predict_proba(Z[v])[:, 1]
        loss = float(np.mean((pred - y[v]) ** 2))
        err = int(np.sum((pred >= 0.5) != y[v]))
        weight = clf.coef_[0] / sd
        fits.append(
            dict(
                w=dict(zip(keys, weight.tolist())),
                b=float(clf.intercept_[0] - mu @ weight),
                c=c,
                brier=loss,
                wrong=err,
            )
        )
    models[arm] = min(fits, key=lambda d: (d["wrong"], d["brier"], d["c"]))
    print(arm, models[arm]["wrong"], models[arm]["brier"])
models["T"] = models["Tbasic"]
(ROOT / "assets/switch.json").write_text(json.dumps(models, indent=2))
