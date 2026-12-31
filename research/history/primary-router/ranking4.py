"""Conservative contextual outcome comparisons. No exploration or model authority."""

from collections import defaultdict
from statistics import median

import history

VERSION = "matched-4.1"


def select(rows):
    """Compare within context. Reserve the newest group per arm for confirmation.

    This is observational and cannot establish the causal value of a helper.
    Recompute from scratch so regression, missing data or expiry retracts a proposal.
    Each row contains an execution arm, first-pass result, elapsed seconds and tokens.
    """
    by_arm = defaultdict(list)
    for arm, first, seconds, tokens in rows:
        by_arm[arm].append((first, seconds, tokens))
    eligible = {k: v for k, v in by_arm.items() if len(v) >= 60}
    if len(eligible) < 2:
        return None

    def interval(sample):
        return history.wilson(sum(x[0] for x in sample), len(sample))

    def cost(sample, index):
        values = [x[index] for x in sample if x[index] is not None]
        return median(values) if len(values) >= 30 else float("inf")

    # Rows are newest first. Historical ranking never observes the latest 30.
    scores = {
        k: (interval(v[30:]), cost(v[30:], 2), cost(v[30:], 1))
        for k, v in eligible.items()
    }
    winner = max(
        scores, key=lambda key: (scores[key][0][0], -scores[key][1], -scores[key][2])
    )
    older = scores[winner][0][0]
    recent = interval(eligible[winner][:30])[0]
    for k, values in eligible.items():
        if k != winner and (
            older <= scores[k][0][1] or recent <= interval(values[:30])[1]
        ):
            return None
    return winner


def proposals(groups):
    # Compare one dimension at a time, keeping workload and other choices fixed.
    answers = []
    for label, idx in (
        ("lead_effort", (6, 7)),
        ("helpers", (8,)),
        ("consultation", (9,)),
    ):
        cohorts = defaultdict(list)
        for band, values in groups.items():
            context = tuple(v for i, v in enumerate(band) if i not in idx)
            arm = tuple(band[i] for i in idx)
            for timestamp, first, seconds, tokens in values:
                cohorts[context].append((timestamp, arm, first, seconds, tokens))
        for context, examples in cohorts.items():
            winner = select([r[1:] for r in sorted(examples, key=lambda r: -r[0])])
            if winner is not None:
                answers.append({"target": label, "context": context, "arm": winner})
    return {"version": VERSION, "shadow": answers}
