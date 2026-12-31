import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from evidence import delta

cuts = [0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6]


def train(X, y, c):
    models = [LogisticRegression(C=c, max_iter=500).fit(X, y > k) for k in range(3)]
    return np.stack([m.coef_[0] for m in models]), np.array(
        [m.intercept_[0] for m in models]
    )


def prob(X, w, b):
    return np.minimum.accumulate(
        1 / (1 + np.exp(-np.clip(X @ w.T + b, -40, 40))), axis=-1
    )


def choose(p, prev, cut, margin, k=False):
    dest = int(sum(p >= cut))
    if prev < 0:
        return dest
    if k:
        return prev if prev == dest + 1 and p[dest] >= cut - 0.05 else dest
    # Compare each candidate current choice against the boundary on either side.
    if dest > prev and p[prev] < cut + margin:
        return prev
    if dest < prev and p[prev - 1] >= cut - margin:
        return prev
    return dest


def select(X, y, g, k=False, L=False):
    folds = list(GroupKFold(8).split(X, y, g))
    best = None
    for c in [0.1, 1, 10]:
        P = np.zeros((len(y), 3))
        for a, b in folds:
            assert not set(g[a]) & set(g[b])
            P[b] = prob(X[b], *train(X[a], y[a], c))
        for cut in cuts:
            for margin in [0.03, 0.08] if L else [0.0]:
                pred = []
                for i, p in enumerate(P):
                    prev = pred[-1] if i and g[i] == g[i - 1] else -1
                    pred.append(choose(p, prev, cut, margin))
                r = np.array(pred)
                edge = g[1:] == g[:-1]
                req = edge & (y[1:] != y[:-1])
                move = r[1:] != r[:-1]
                ok = r == y
                suff = sum(r >= y)
                merit = (
                    sum(ok) - max(0, round(len(y) * 113 / 132) - suff)
                    if k
                    else sum(ok)
                    + 2 * sum(req & move & ok[1:])
                    + sum(req & ok[1:] & ok[:-1])
                    - sum(edge & move & (r[:-1] == y[1:]))
                    - 2 * max(0, int(np.ceil(0.95 * len(y))) - suff)
                )
                if not best or merit > best[0]:
                    best = (int(merit), c, cut, margin)
    return best


def design(z, g):
    return np.stack(
        [
            delta(v, z[i - 1] if i and g[i] == g[i - 1] else None)
            for i, v in enumerate(z)
        ]
    )
