"""Experimental, offline-only paired outcome learner. No prices or proxy labels."""

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


@dataclass(frozen=True)
class Pair:
    project: str
    family: str
    start: str
    # stable pre-decision measurements, identical across the two actions
    features: tuple[float, ...]
    astra: bool | None
    sol: bool | None

    def category(self):
        if type(self.astra) != bool or type(self.sol) != bool:
            return "unknown"
        return {
            (True, True): "both",
            (True, False): "astra-only",
            (False, True): "sol-only",
            (False, False): "neither",
        }[self.astra, self.sol]


def split(rows):
    # Connected components keep both grouping axes intact even when they cross.
    groups = []
    for r in rows:
        key = {("project", r.project), ("family", r.family)}
        linked = [(ids, rs) for ids, rs in groups if key & ids]
        groups = [(ids, rs) for ids, rs in groups if not (key & ids)]
        groups.append(
            (
                key.union(*(k for k, _ in linked)),
                [r] + [x for _, rs in linked for x in rs],
            )
        )
    bins = [[], [], []]
    for ids, rs in sorted(groups, key=lambda g: (-len(g[1]), sorted(g[0]))):
        dest = min(range(3), key=lambda j: len(bins[j]) / [0.6, 0.2, 0.2][j])
        bins[dest].extend(rs)
    return bins


def train_fixtures(rows):
    if any(not (r.project and r.family and r.start) for r in rows):
        raise ValueError("missing group")
    if len({r.start for r in rows}) != len(rows):
        raise ValueError("duplicate fork")
    train, cal, test = split([r for r in rows if r.category() != "unknown"])
    if any(len(part) < n for part, n in zip((train, cal, test), (60, 20, 20))):
        return None
    for part in (train, cal):
        for action in ("astra", "sol"):
            if (
                min(
                    sum(getattr(x, action) == flag for x in part)
                    for flag in (True, False)
                )
                < 5
            ):
                return None
    models = {}
    brier = {}
    for action in ("astra", "sol"):

        def data(part):
            return np.array([r.features for r in part]), np.array(
                [getattr(r, action) for r in part]
            )

        fit = make_pipeline(
            StandardScaler(), LogisticRegression(C=0.1, max_iter=500)
        ).fit(*data(train))

        def scores(x):
            return fit.decision_function(x).reshape(-1, 1)

        x, y = data(cal)
        calibrator = LogisticRegression(C=1).fit(scores(x), y)
        x, y = data(test)
        brier[action] = float(
            np.mean((calibrator.predict_proba(scores(x))[:, 1] - y) ** 2)
        )
        models[action] = (fit, calibrator)
    return dict(
        origin="fixtures",
        sizes=list(map(len, (train, cal, test))),
        brier=brier,
        models=models,
    )


def estimate(result, features):
    if result is None:
        return None
    return {
        action: float(cal.predict_proba([[fit.decision_function([features])[0]]])[0, 1])
        for action, (fit, cal) in result["models"].items()
    }


def train_live(_):
    raise PermissionError("No verified provider pairs or live authorization")
