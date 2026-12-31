import sys

sys.path.insert(0, ".")
from common import *
from state8k import extract, representation, legacy_features
from split import rows
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold


def fit(x, y, c):
    models = [LogisticRegression(C=c, max_iter=500).fit(x, y > j) for j in range(3)]
    return np.stack([m.coef_[0] for m in models]), np.array(
        [m.intercept_[0] for m in models]
    )


init()
rr = list(rows("dev"))
y = np.array([r["target_tier_id"] for r in rr])
groups = [r["instance_id"] for r in rr]
features = []
old = []
signals = []
for r in rr:
    e = extract(r["messages"])
    m, x = representation(e)
    t, h = legacy(r["messages"])
    old.append(legacy_features(t, h))
    features.append(x)
    signals.append(m)
np.savez("development.npz", x=features, old=old)
json.dump(signals, open("logs/signals", "w"))
for variant, x in [("task", np.array(features)[:, :384]), ("step", np.array(features))]:
    best = None
    for c in [0.1, 1, 10]:
        ps = np.zeros((len(y), 3))
        for train, test in GroupKFold(n_splits=8).split(x, y, groups):
            assert not set(np.array(groups)[train]) & set(np.array(groups)[test])
            w, b = fit(x[train], y[train], c)
            ps[test] = 1 / (1 + np.exp(-(x[test] @ w.T + b)))
        ps = np.minimum.accumulate(ps, 1)
        for cut in [0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6]:
            pred = (ps >= cut).sum(1)
            ok = int((pred == y).sum())
            suff = int((pred >= y).sum())
            merit = (ok - max(0, 113 - suff), -c)
            if best is None or merit > best[0]:
                best = (merit, c, cut, ok, suff, pred.tolist())
        print(variant, c, "brier", np.mean((ps - (y[:, None] > np.arange(3))) ** 2))
    print("best", variant, best[:5])
    if variant == "step":
        w, b = fit(x, y, best[1])
        np.savez("ordinal.npz", weights=w, bias=b, cut=best[2])
        json.dump(best[-1], open("logs/oof", "w"))
