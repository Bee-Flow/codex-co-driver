import sys

sys.path.insert(0, ".")
from features import dataset
from model import np, train, prob, choose, GroupKFold, LogisticRegression
import json
from functools import lru_cache

heads = ["Top", "M", "NoChange"]


def logit(p):
    p = np.clip(p, 1e-7, 1 - 1e-7)
    return np.log(p / (1 - p))


def matrix(name, top, static, extra):
    a = logit(top).reshape(-1, 1)
    if name == "Top":
        return a
    return np.c_[a, static if name == "NoChange" else extra]


def line(X, y, c):
    if min(sum(y), sum(~y)) < 2 or len(y) < 10:
        return None
    scale = X.std(0)
    scale[scale < 1e-6] = 1
    mu = X.mean(0)
    clf = LogisticRegression(C=c, max_iter=500).fit((X - mu) / scale, y)
    w = clf.coef_[0] / scale
    return dict(w=w.tolist(), b=float(clf.intercept_[0] - w @ mu))


def score(x, f):
    return x @ f["w"] + f["b"]


def risk(x, f):
    raw = score(x, f["stack"]).reshape(-1, 1)
    return 1 / (1 + np.exp(-np.clip(score(raw, f["cal"]), -40, 40)))


def fit():
    rr, folds, D = dataset()
    g = np.array([r["instance_id"] for r in rr])
    y = np.array([r["target_tier_id"] for r in rr])
    Y = y == 3
    x, z, static, extra = [
        np.stack([d[k] for d in D]) for k in ("x", "z", "static", "extra")
    ]
    safe = np.array(
        [
            not any(
                d["flags"][k] for k in ["pending", "stray", "unresolved", "conflict"]
            )
            for d in D
        ]
    )

    def split(a, n):
        for i, j in GroupKFold(n).split(x[a], y[a], g[a]):
            assert not set(g[a[i]]) & set(g[a[j]])
            yield a[i], a[j]

    @lru_cache(maxsize=256)
    def base(a, b):
        a, b = np.array(a), np.array(b)
        assert not set(g[a]) & set(g[b])
        P = prob(x[b], *train(x[a], y[a], 1))
        N = prob(z[b], *train(z[a], y[a], 1))
        prior = []
        for i, v in zip(b, P):
            if D[i]["reset"]:
                p = -1
            prior.append(p)
            p = choose(v, p, 0.4, 0.05)
        return np.array(prior) == 3, P[:, 2], N[:, 2], P[:, 2] < 0.35

    def inputs(a, b):
        elig, p, n, cap = base(tuple(a), tuple(b))
        return {
            k: (matrix(k, n if k == "NoChange" else p, static[b], extra[b]), elig, cap)
            for k in heads
        }

    def stack(a):
        pieces = [(v, inputs(t, v)) for t, v in split(a, 3)]
        fits = {}
        for k in heads:
            ids = np.concatenate([v for v, _ in pieces])
            X = np.vstack([d[k][0] for _, d in pieces])
            mask = np.concatenate([d[k][1] for _, d in pieces])
            fits[k] = line(X[mask], Y[ids[mask]], 0.1)
        return fits

    def calibrated(a):
        raw = {k: [] for k in heads}
        truth = []
        for t, v in split(a, 3):
            fits = stack(t)
            features = inputs(t, v)
            truth.extend(Y[v[features["M"][1]]])
            for k in heads:
                X, mask, _ = features[k]
                if fits[k]:
                    raw[k].extend(score(X[mask], fits[k]))
        fits = stack(a)
        for k in heads:
            cal = (
                line(np.array(raw[k]).reshape(-1, 1), np.array(truth, dtype=bool), 1)
                if len(raw[k]) == len(truth)
                else None
            )
            fits[k] = dict(stack=fits[k], cal=cal) if fits[k] and cal else None
        return fits

    output = {}
    for j, f in enumerate(folds[1:], 1):
        a = np.flatnonzero(np.isin(g, f["train"]))
        b = np.flatnonzero(np.isin(g, f["test"]))
        assert len(a) + len(b) == 336 and not {s.rsplit("-", 1)[0] for s in g[a]} & {
            s.rsplit("-", 1)[0] for s in g[b]
        }
        book = {k: [] for k in heads}
        for t, v in split(a, 4):
            fits = calibrated(t)
            features = inputs(t, v)
            for k in heads:
                X, mask, cap = features[k]
                p = risk(X, fits[k]) if fits[k] else np.where(cap, 0.0, 1.0)
                for i, r in zip(v[mask], p[mask]):
                    book[k].append((float(r), bool(Y[i]), bool(safe[i])))
        final = calibrated(a)
        for k, records in book.items():
            best = None
            for i in range(1, 61):
                chosen = [
                    u for r, u, ok in records if r <= i / 100 and (ok or k == "Top")
                ]
                bad = sum(chosen)
                if (
                    len(chosen) >= 5
                    and 7 * bad <= len(chosen)
                    and 225 * bad <= 4 * len(records)
                ):
                    item = (len(chosen) - bad, -bad, -i)
                    if best is None or item > best:
                        best = item
            final[k] = dict(
                model=final[k],
                threshold=-best[2] / 100 if best and final[k] else None,
                validation=best,
                eligible=len(records),
            )
        output[j] = final
        print(
            j,
            [
                (k, v["threshold"], v["validation"], v["eligible"])
                for k, v in final.items()
            ],
            flush=True,
        )
    with open("heads.json", "x") as out:
        json.dump(output, out, indent=2)


if __name__ == "__main__":
    fit()
