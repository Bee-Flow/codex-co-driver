#!/usr/bin/env python3
"""Compare initial team-size plans for caller-supplied cases, without inference."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import runpy
import tempfile


LAUNCHERS = Path(__file__).resolve().parents[1] / "cli"


@dataclass(frozen=True)
class Case:
    group: str
    turns: list[str]
    minimum: int
    maximum: int


@dataclass(frozen=True)
class Plan:
    helpers: int
    lead: tuple[str, str]

    def matches(self, case):
        return case.minimum <= self.helpers <= case.maximum


def load_cases(source):
    cases = []
    identifiers = set()
    for line_number, line in enumerate(source, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if set(row) != {"id", "group", "turns", "min_helpers", "max_helpers"}:
                raise ValueError
            identifier, group = row["id"], row["group"]
            turns, lower, upper = row["turns"], row["min_helpers"], row["max_helpers"]
            if not isinstance(identifier, str) or not identifier.strip() or identifier in identifiers:
                raise ValueError
            if not isinstance(group, str) or not group.strip():
                raise ValueError
            if not isinstance(turns, list) or not turns or not all(isinstance(t, str) and t.strip() for t in turns):
                raise ValueError
            if type(lower) is not int or type(upper) is not int or not 0 <= lower <= upper <= 2:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"Invalid or duplicate case at line {line_number}. See the input schema.") from None
        identifiers.add(identifier)
        cases.append(Case(group, turns, lower, upper))
    if not cases:
        raise ValueError("Provide at least one labeled case.")
    return cases


def replay(launcher, cases, scratch):
    namespace = runpy.run_path(str(launcher))
    namespace["choose"].__globals__.update(
        SHARE_STATS=False, EXTRA_LIMIT=2, REVIEW="off", MAX_HELPERS=2,
        EXPLICIT_ONLY=False, REUSE=True, UNCACHED_LIMIT=0,
    )
    catalog = {model: namespace["LEVELS"] for model in namespace["MODELS"].values()}
    plans = []
    for case in cases:
        memory = namespace["Memory"]()
        pool = namespace["WorkerPool"]()
        meter = namespace["Meter"]()
        try:
            for prompt in case.turns:
                route = namespace["choose"](prompt, memory, catalog)
                planned = namespace["Round"](prompt, route, memory, catalog, [], scratch, pool, meter)
                memory.accept(route)
                planned.complete()
            plans.append(Plan(len(planned.jobs), (route.model, route.effort)))
        finally:
            pool.clear(True)
            meter.close()
    return plans


def summarize(pairs):
    cases, reference, candidate = zip(*pairs, strict=True)

    def totals(plans):
        return {
            "matches": sum(plan.matches(case) for case, plan in zip(cases, plans, strict=True)),
            "helpers_planned": sum(plan.helpers for plan in plans),
            "excess_helpers": sum(max(0, plan.helpers - case.maximum)
                                  for case, plan in zip(cases, plans, strict=True)),
            "missing_helpers": sum(max(0, case.minimum - plan.helpers)
                                   for case, plan in zip(cases, plans, strict=True)),
        }

    gains = sum(new.matches(case) and not old.matches(case) for case, old, new in pairs)
    losses = sum(old.matches(case) and not new.matches(case) for case, old, new in pairs)
    return {
        "conversations": len(cases), "8Z.4": totals(reference), "8Z.5": totals(candidate),
        "gains": gains, "losses": losses,
        "change_percentage_points": round(100 * (gains - losses) / len(cases), 2),
        "same_lead_settings": sum(old.lead == new.lead for _, old, new in pairs),
    }


def bootstrap(groups, count):
    rng = random.Random(855)
    changes = [
        [int(new.matches(case)) - int(old.matches(case)) for case, old, new in pairs]
        for _, pairs in sorted(groups.items())
    ]
    samples = sorted(
        100 * sum(sum(rng.choices(stratum, k=len(stratum))) for stratum in changes) / count
        for _ in range(10_000)
    )
    return [round(samples[249], 2), round(samples[9750], 2)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=argparse.FileType("r", encoding="utf-8"), metavar="CASES.jsonl")
    parser.add_argument("--by-group", action="store_true", help="Include the input group labels with aggregates")
    args = parser.parse_args()
    try:
        with args.cases as source:
            cases = load_cases(source)
    except ValueError as exc:
        parser.error(str(exc))
    paths = [LAUNCHERS / f"codex-codriver-8z{version}.py" for version in (4, 5)]
    with tempfile.TemporaryDirectory(prefix="codriver-replay-") as directory:
        reference, candidate = [replay(path, cases, directory) for path in paths]
    pairs = list(zip(cases, reference, candidate, strict=True))
    groups = defaultdict(list)
    for result in pairs:
        groups[result[0].group].append(result)
    report = {
        "scope": "Initial specialist count on the final user turn",
        "launchers": {
            tag: hashlib.sha256(path.read_bytes()).hexdigest()
            for tag, path in zip(("8Z.4", "8Z.5"), paths, strict=True)
        },
        "all": summarize(pairs),
        "paired_bootstrap_95_percentage_points": bootstrap(groups, len(pairs)),
    }
    solo = [result for result in pairs if result[0].maximum == 0]
    if solo:
        report["solo_expected"] = summarize(solo)
    if args.by_group:
        report["groups"] = {group: summarize(items) for group, items in sorted(groups.items())}
    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
