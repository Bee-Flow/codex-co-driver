"""Fit 8S head baselines from approved training and development inputs."""

import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

LOCAL = Path(__file__).resolve().parent
MATERIAL = LOCAL.parents[1] / "phase8s"
LEGACY = LOCAL.parents[1] / "phase8r_en"
sys.path[:0] = [str(MATERIAL), str(LEGACY)]
# dev_probe reads its optional legacy directory from argv and validates BGE's digest.
from dev_probe import calibrate, fit, labels, load_file, load_text, read_dataset, summarize, vec


def cached_embeddings(rows):
    key = hashlib.sha256(json.dumps(labels(rows)).encode()).hexdigest()
    array = np.load(MATERIAL / "tmp" / f"{key}.npy", allow_pickle=False)
    assert array.shape == (len(rows), 5, 384) and array.dtype == np.float32
    assert np.isfinite(array).all()
    return array


def decision_stats(scope, action, threshold):
    repair, hold = (action >= 0).T
    cutoff = np.broadcast_to(threshold, (len(scope),))
    metrics = summarize(scope, repair, hold, cutoff)
    metrics.update(
        n=len(scope),
        repair_blocked=int((~repair).sum()),
        hold_action_errors=int(hold.sum()),
        hold_any_triggers=int(((scope >= cutoff[:, None]).any(axis=1) & hold).sum()),
        hold_conversation_triggers=int(((scope >= cutoff[:, None]) & hold[:, None]).sum()),
    )
    return metrics


def fold_thresholds(scope, action):
    threshold = np.zeros(len(scope))
    for fold in range(5):
        test = np.arange(len(scope)) % 5 == fold
        threshold[test] = calibrate(scope[~test], action[~test, 0] >= 0)
    return threshold


def control_stats(items, scores):
    results = {}
    for kind in ("repair", "hold"):
        ids = [
            (item["id"], float(score))
            for item, score in zip(items, scores, strict=True)
            if item["expected"] == kind
        ]
        results[kind] = {
            "total": len(ids),
            "wrong_ids": [name for name, score in ids if (score >= 0) != (kind == "repair")],
            "scores": dict(ids),
        }
    return results


def count_features(rows):
    return np.array([[len(text.split()) for text in row[2:4]] for row in rows], dtype=float)


def repeated_final(embeddings):
    return np.repeat(embeddings[:, 3:4], 2, axis=1)


def diagnostic_probe(train, train_weight, dev, target, dev_action, target_action):
    classifier = LogisticRegression(C=40, solver="liblinear", max_iter=400, random_state=818)
    classifier.fit(
        train.reshape(-1, train.shape[-1]),
        np.tile([0, 1], len(train)),
        sample_weight=np.repeat(train_weight, 2),
    )
    dev_scope = dev @ classifier.coef_[0] + classifier.intercept_[0]
    target_scope = target @ classifier.coef_[0] + classifier.intercept_[0]
    threshold = calibrate(dev_scope, dev_action[:, 0] >= 0)
    return {
        "threshold": float(threshold),
        "test": decision_stats(target_scope, target_action, threshold),
    }


def shuffled_scope(embeddings, scope_weight, scope_bias):
    # Rotate goal vectors across families without regard to scope or action labels.
    rolled_goal = np.roll(embeddings[:, 0:1], shift=1, axis=0)
    return (embeddings[:, 1:3] - 0.25 * rolled_goal) @ scope_weight + scope_bias


def write_json(name, data, compact=False):
    path = LOCAL / name
    temp = path.with_suffix(".tmp")
    kwargs = {"separators": (",", ":")} if compact else {"indent": 2}
    temp.write_text(json.dumps(data, allow_nan=False, **kwargs) + "\n")
    temp.replace(path)


def main():
    old_rows = read_dataset(LEGACY / "train_8r.json")
    dev_rows = read_dataset(LEGACY / "dev_8r.json")
    source_rows = {author: load_text(f"train-{author.lower()}.txt") for author in "ABC"}
    actions = [line.split("\t") for line in (MATERIAL / "sources/actions.tsv").read_text().splitlines()]
    with (MATERIAL / "dev/intent-controls.tsv").open() as file:
        controls = list(csv.DictReader(file, delimiter="\t"))
    assert [len(old_rows), len(dev_rows), len(actions), len(controls)] == [180, 60, 80, 24]
    assert len({item["id"] for item in controls}) == 24
    assert [sum(item["expected"] == kind for item in controls) for kind in ("repair", "hold")] == [10, 14]
    control_text = {item["instruction"] for item in controls}
    training_text = {field for row in [*old_rows, *sum(source_rows.values(), [])] for field in row[1:]}
    training_text.update(field for _, repair, hold in actions for field in (repair, hold))
    assert not control_text & training_text
    old = cached_embeddings(old_rows)
    dev = cached_embeddings(dev_rows)
    source = {author: cached_embeddings(rows) for author, rows in source_rows.items()}
    action_bank = cached_embeddings(
        [["en", "goal", "evidence", "evidence", repair, hold] for _, repair, hold in actions]
    )
    control_bank = cached_embeddings(
        [["en", item["instruction"], "goal", "evidence", "fix", "wait"] for item in controls]
    )[:, 0]
    legacy = load_file(LEGACY / "models/linear.safetensors")
    legacy_w, legacy_b = legacy["W"].numpy(), legacy["B"].numpy()
    historical = json.loads((MATERIAL / "dev/candidate.json").read_text())

    comparison = {}
    diagnostics = {}
    for excluded in ("A", "B", "C", "all"):
        included = [author for author in "ABC" if author != excluded]
        train = np.concatenate([old, *(source[author] for author in included)])
        rows = [*old_rows, *(row for author in included for row in source_rows[author])]
        weights = np.r_[np.full(len(old), 0.25), np.ones(len(train) - len(old))]
        target = source.get(excluded, dev)
        target_rows = source_rows.get(excluded, dev_rows)
        scope_w, scope_b = fit(train, weights, "expanded")
        action_train = np.concatenate([train, action_bank])
        action_weights = np.repeat(np.r_[weights, np.ones(len(action_bank))], 2)
        action_fit = LogisticRegression(C=40, solver="liblinear", max_iter=400, random_state=818)
        action_fit.fit(
            action_train[:, 3:5].reshape(-1, 384),
            np.tile([1, 0], len(action_train)),
            sample_weight=action_weights,
        )
        action_w, action_b = action_fit.coef_[0], action_fit.intercept_[0]
        scope_dev = vec(dev, "expanded") @ scope_w + scope_b
        scope_test = vec(target, "expanded") @ scope_w + scope_b
        action_dev = dev[:, 3:5] @ action_w + action_b
        action_test = target[:, 3:5] @ action_w + action_b
        threshold = calibrate(scope_dev, action_dev[:, 0] >= 0)
        metrics = decision_stats(scope_test, action_test, threshold)
        prior_threshold = fold_thresholds(scope_dev, action_dev) if excluded == "all" else threshold
        prior_metrics = decision_stats(scope_test, action_test, prior_threshold)
        action_controls = control_stats(controls, control_bank @ action_w + action_b)
        prior_metrics["raw_action_controls"] = {
            kind: len(stats["wrong_ids"]) for kind, stats in action_controls.items()
        }
        expected = historical["development" if excluded == "all" else excluded]["scope_action"]
        assert {k: prior_metrics[k] for k in expected} == expected, (prior_metrics, expected)

        comparison[excluded] = {
            "dev_action": action_dev.tolist(),
            "test_action": action_test.tolist(),
            "threshold": float(threshold),
            **{metric: metrics[metric] for metric in ("pairs", "extra", "miss")},
        }
        legacy_scope = vec(dev, "expanded") @ legacy_w[0] + legacy_b[0]
        legacy_target = vec(target, "expanded") @ legacy_w[0] + legacy_b[0]
        legacy_action = target[:, 3:5] @ legacy_w[1] + legacy_b[1]
        legacy_dev_action = dev[:, 3:5] @ legacy_w[1] + legacy_b[1]
        diagnostics[excluded] = {
            "source_training_counts": {"legacy": len(old), **{a: len(source[a]) for a in included}},
            "eligible_dev_budget": 4,
            "calibrated_dev": decision_stats(scope_dev, action_dev, threshold),
            "same_data": metrics,
            "reproduced_prior": prior_metrics,
            "raw_action_controls": action_controls,
            "length_only": diagnostic_probe(
                count_features(rows)[..., None],
                weights,
                count_features(dev_rows)[..., None],
                count_features(target_rows)[..., None],
                action_dev,
                action_test,
            ),
            "final_turn_only": diagnostic_probe(
                repeated_final(train),
                weights,
                repeated_final(dev),
                repeated_final(target),
                action_dev,
                action_test,
            ),
            "goal_shuffle": {
                "description": "one-family test-time rotation, original development threshold",
                "test": decision_stats(shuffled_scope(target, scope_w, scope_b), action_test, threshold),
            },
            "8R_linear": decision_stats(legacy_target, legacy_action, 0),
            "8R_recalibrated": decision_stats(
                legacy_target,
                legacy_action,
                calibrate(legacy_scope, legacy_dev_action[:, 0] >= 0),
            ),
            "8R_linear_with_same_action": decision_stats(
                legacy_target,
                action_test,
                calibrate(legacy_scope, action_dev[:, 0] >= 0),
            ),
            "same_data_with_8R_action": decision_stats(
                scope_test,
                legacy_action,
                calibrate(scope_dev, legacy_dev_action[:, 0] >= 0),
            ),
        }
        if excluded == "B":
            family_ids = [
                line.split("|", 1)[0]
                for line in (MATERIAL / "sources/train-b.txt").read_text().splitlines()
            ]
            retained = np.array([family != "tb013" for family in family_ids])
            assert retained.sum() == len(target) - 1
            diagnostics[excluded]["tb013_sensitivity_only"] = {
                "score_excluding_one_flagged_family": decision_stats(
                    scope_test[retained], action_test[retained], threshold
                )
            }
        if excluded == "all":
            W = np.array([scope_w, action_w], dtype=np.float32)
            B = np.array([scope_b, action_b], dtype=np.float32)
            stored_scope = vec(dev, "expanded") @ W[0] + B[0]
            stored_action = dev[:, 3:5] @ W[1] + B[1]
            stored_threshold = np.array(calibrate(stored_scope, stored_action[:, 0] >= 0), dtype=np.float32)
            assert decision_stats(stored_scope, stored_action, stored_threshold) == metrics
            assert np.array_equal(action_dev >= 0, stored_action >= 0)
            comparison[excluded]["threshold"] = float(stored_threshold)
            np.savez(LOCAL / "heads.tmp.npz", W=W, B=B, threshold=stored_threshold)
            (LOCAL / "heads.tmp.npz").replace(LOCAL / "heads.npz")
    write_json("comparison.json", comparison, compact=True)
    write_json("comparison_diagnostics.json", diagnostics)


if __name__ == "__main__":
    main()
