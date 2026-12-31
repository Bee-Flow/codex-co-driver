"""Fit independent intent and language heads to curated examples. No production prompt history is read."""

import argparse
import fcntl
import hashlib
import json
import math
import os
import random
import time
import zlib
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile

import learning
import ml_runtime as runtime
from semantic import classify

SEEDS = runtime.BASE / "semantic/intents.json"
SEED_DIGEST = "3d6cf349f15e17dfd6ff4f4bbe681550264ba97faa3a2b0d33ab5a79430eea65"
# Extra Dutch examples in the reviewed synthetic fixture, indexed from zero.
NL = {
    "discovery": (18, 19),
    "documentation": (18, 19),
    "research": (17, 18, 19),
    "implementation": (17,),
    "refactor": (18, 19, 20),
    "debugging": (18, 19, 20),
    "testing": (21,),
    "performance": (19,),
    "architecture": (19,),
    "migration": (19,),
    "review": (18, 19),
    "visual": (20, 21, 22),
    "infrastructure": (21,),
    "integration": (19,),
}


def seeds():
    data = SEEDS.read_bytes()
    if hashlib.sha256(data).hexdigest() != SEED_DIGEST:
        raise ValueError("Update language annotations before changing the seed fixture")
    for label, examples in json.loads(data).items():
        for i, example in enumerate(examples):
            yield label, "nl" if i // 4 in (1, 3) or i in NL[label] else "en", example


def examples(data, flags=None):
    seen = set()
    for i, line in enumerate(data.decode("utf-8").splitlines(), 1):
        values = line.split("\t")
        if flags is not None:
            ref = values.pop(0)
            if (
                len(ref) != 24
                or any(c not in "0123456789abcdef" for c in ref)
                or ref in seen
            ):
                raise ValueError(f"Invalid correction reference on line {i}")
            seen.add(ref)
        if (
            i > 2048
            or len(values) != 3
            or values[0] not in runtime.LABELS
            or values[1] not in ("nl", "en")
            or not 1 <= len(values[2].strip()) <= 1024
            or not values[2].isprintable()
        ):
            raise ValueError(f"Invalid curated example on line {i}")
        if flags is None or ref in flags:
            yield tuple(values)


def corpus(path):
    if path:
        if path.stat().st_size > 4 * 1024**2:
            raise ValueError("Curated corpus exceeds four MiB")
        yield from examples(path.read_bytes())


def fingerprint(text):
    return hashlib.sha256(" ".join(text.casefold().split()).encode()).hexdigest()


def unique(rows):
    seen = set()
    for _, _, text in rows:
        key = fingerprint(text)
        if key in seen:
            raise ValueError("Duplicate or overlapping training/evaluation text")
        seen.add(key)


def fit(rows, kind):
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import RidgeClassifier
    from sklearn.multioutput import MultiOutputClassifier

    target = np.array([r[:2] for r in rows])
    texts = [r[2] for r in rows]
    analyzer = partial(runtime.terms, kind=kind)
    vectorizer = TfidfVectorizer(analyzer=analyzer, max_features=32768)
    matrix = vectorizer.fit_transform(texts)
    classifiers = MultiOutputClassifier(
        RidgeClassifier(alpha=1, fit_intercept=False, solver="lsqr", tol=1e-8),
        n_jobs=1,
    ).fit(matrix, target)
    intent, language = classifiers.estimators_
    labels = intent.classes_.tolist()
    vocab = vectorizer.get_feature_names_out()
    idf = vectorizer.idf_
    coefficients = np.vstack([intent.coef_, language.coef_]).T
    weights = np.column_stack((idf, coefficients)).astype("<f4").tolist()
    return {
        "format": 2,
        "kind": kind,
        "labels": labels,
        "weights": dict(zip(vocab, weights, strict=True)),
    }


def calibrate(samples):
    """Estimate P(top intent correct) on out-of-fold margins, independent of the language head."""
    import numpy as np

    x = np.array([s[0] for s in samples]).reshape(-1, 1)
    y = np.array([s[1] for s in samples], dtype=int)
    from sklearn.linear_model import LogisticRegression

    model = LogisticRegression(C=100, tol=1e-9, max_iter=500).fit(x, y)
    return [float(model.coef_[0, 0]), float(model.intercept_[0])]


def train(rows, kind):
    if len(rows) > 1024:
        raise ValueError("Training budget exceeded")
    unique(rows)
    rows = list(rows)
    random.Random(1701).shuffle(rows)
    predictions = []
    for fold in range(5):
        partial_model = fit([row for i, row in enumerate(rows) if i % 5 != fold], kind)
        for expected, _, text in rows[fold::5]:
            label, margin, _ = runtime.score(partial_model, text)
            if label:
                predictions.append((margin, expected == label))
    model = fit(rows, kind)
    model["sigmoid"] = calibrate(predictions)
    import sklearn

    model["backend"] = "sklearn-" + sklearn.__version__
    model["rows"] = len(rows)
    return model


def paired(a, b):
    """One-sided exact McNemar p-value, tested on disagreements only."""
    wins = sum(left and not right for left, right in zip(a, b, strict=True))
    losses = sum(right and not left for left, right in zip(a, b, strict=True))
    n = wins + losses
    p = sum(math.comb(n, k) for k in range(wins, n + 1)) / (2**n)
    return {"wins": wins, "losses": losses, "p": p, "gain": (wins - losses) / len(a)}


def beats(a, b, languages):
    result = paired(a, b)
    for lang in ("nl", "en"):
        mask = [i for i, x in enumerate(languages) if x == lang]
        if len(mask) < 30 or sum(a[i] for i in mask) < sum(b[i] for i in mask):
            return False
    return len(a) >= 100 and result["gain"] >= 0.03 and result["p"] <= 0.01


def cascade(model, text, base):
    if model is not None and base[1] < runtime.WEAK:
        result = runtime.infer(model, text)
        if result["intent"] and result["confidence"] >= runtime.STRONG:
            return result["intent"]
    return base[0]


def decide(state, candidate, champion, rows):
    """Revert to the shipped classifier on confirmed drift. Promotion requires beating both rivals."""
    languages = [r[1] for r in rows]
    baseline, current, challenger = [], [], []
    for label, _, text in rows:
        base = classify(text)
        baseline.append(label == base[0])
        current.append(label == cascade(champion, text, base))
        challenger.append(label == cascade(candidate, text, base))
    state["comparison"] = {
        "n": len(rows),
        "candidate_vs_current": paired(challenger, current),
        "candidate_vs_default": paired(challenger, baseline),
        "by_language": {
            lang: {
                key: sum(value[i] for i, x in enumerate(languages) if x == lang)
                for key, value in (
                    ("n", [True] * len(rows)),
                    ("candidate", challenger),
                    ("default", baseline),
                    ("current", current),
                )
            }
            for lang in ("nl", "en")
        },
        "default_vs_current": paired(baseline, current),
    }
    drift = beats(baseline, current, languages)
    for lang in ("nl", "en"):
        mask = [i for i, x in enumerate(languages) if x == lang]
        if len(mask) >= 30:
            sample = paired([baseline[i] for i in mask], [current[i] for i in mask])
            drift |= sample["gain"] >= 0.05 and sample["p"] <= 0.005
    if drift:
        state["active"] = None
        return "automatic rollback"
    if beats(challenger, current, languages) and beats(challenger, baseline, languages):
        state["active"] = state["candidate"]
        return "promote"
    return "retain"


def atomic(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def pack(model):
    # JSON header and little-endian float32 coefficients. No executable format.
    import numpy as np

    header = dict(model)
    weights = header.pop("weights")
    header["features"] = list(weights)
    data = np.asarray(list(weights.values()), dtype="<f4")
    if not np.isfinite(data).all() or data.shape != (len(weights), 16):
        raise ValueError("Invalid coefficients")
    return zlib.compress(
        json.dumps(header, allow_nan=False).encode() + b"\n" + data.tobytes(), 1
    )


def publish(args, directory):
    manifest = directory / "state.json"
    previous = json.loads(manifest.read_bytes()) if manifest.exists() else {}
    if args.rollback:
        atomic(
            manifest,
            json.dumps(
                {**previous, "active": None, "decision": "manual rollback"}
            ).encode(),
        )
        return
    if args.periodic and not learning.due(previous):
        print("Not due")
        return
    batch = learning.inputs(
        args.augment, args.evaluate, args.corrections, args.history, args.periodic
    )
    if args.periodic and not learning.changed(previous, batch):
        print("No changes")
        return
    data, review, flags, validation_data, source = batch
    corrected = list(examples(review, flags))
    extra = [*examples(data), *corrected]
    rows = [*seeds(), *extra]
    last = previous.get("last_validation")
    if args.periodic and learning.digest(validation_data) == last:
        validation_data = b""
    validation = list(examples(validation_data))
    unique(rows + validation)
    ledger, record = learning.reservation(directory, previous, rows, validation)
    active = previous.get("active")
    champion = runtime.load(directory, active) if active else None
    if validation:
        for version in {active, previous.get("candidate")} - {None}:
            prior_inputs = set(runtime.load(directory, version).get("extra", []))
            if any(fingerprint(text) in prior_inputs for _, _, text in validation):
                raise ValueError("Evaluation overlaps previous model training")

    model = train(rows, args.kind)
    if extra:
        model["extra"] = [fingerprint(text) for _, _, text in extra]
    packed = pack(model)
    version = learning.digest(packed)[:16]
    artifact = directory / (version + ".z")
    if not artifact.is_file() or artifact.read_bytes() != packed:
        atomic(artifact, packed)
    runtime.load.cache_clear()
    candidate = runtime.load(directory, version)
    state = {
        "candidate": version,
        "trained": int(time.time()),
        "active": active,
        "decision": "shadow",
        "backend": model["backend"],
        "rows": len(rows),
        "corrections": len(corrected),
        "source": source,
        "last_validation": last,
        "ledger": 1,
    }
    atomic(ledger, record)
    if validation:
        state["last_validation"] = learning.digest(validation_data)
        state["decision"] = decide(state, candidate, champion, validation)
        if state["decision"] == "promote" and not args.promote:
            state.update(active=active, decision="eligible (shadow)")
    atomic(manifest, json.dumps(state, indent=2).encode())
    print(json.dumps({**state, "bytes": len(packed)}))


def status(args):
    manifest = args.directory / "state.json"
    state = json.loads(manifest.read_bytes()) if manifest.exists() else {}
    flags = learning.reports(args.history) if args.history.exists() else None
    if args.reports:
        print(json.dumps({"reports": flags}))
        return
    print(
        json.dumps(
            {
                **state,
                "wrong_route_reports": len(flags) if flags is not None else None,
                "periodic_cooldown_complete": learning.due(state),
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--kind", choices=("word", "char", "combined"), default="combined"
    )
    parser.add_argument("--augment", type=Path, help="Reviewed synthetic examples only")
    parser.add_argument(
        "--evaluate", type=Path, help="Fresh, independent labeled synthetic TSV"
    )
    parser.add_argument(
        "--corrections",
        type=Path,
        help="Reviewed synthetic corrections keyed to explicit reports",
    )
    parser.add_argument("--history", type=Path, default=learning.HISTORY)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--periodic",
        action="store_true",
        help="Weekly offline training with optional sibling validation.tsv and corrections.tsv",
    )
    mode.add_argument(
        "--promote",
        action="store_true",
        help="Permit activation only if all independent gates pass",
    )
    mode.add_argument(
        "--rollback", action="store_true", help="Switch back to the compact baseline"
    )
    mode.add_argument(
        "--status",
        action="store_true",
        help="Model state and aggregate wrong-route count",
    )
    mode.add_argument(
        "--reports",
        action="store_true",
        help="Opaque flagged report references and old categories",
    )
    parser.add_argument("--directory", type=Path, default=runtime.MODELS)
    args = parser.parse_args()
    if args.periodic and (not args.augment or args.evaluate or args.corrections):
        parser.error("--periodic expects only --augment with sibling files")
    if args.promote and not args.evaluate:
        parser.error("--promote requires fresh --evaluate data")
    if args.status or args.reports:
        return status(args)
    args.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (args.directory / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        publish(args, args.directory)


if __name__ == "__main__":
    main()
