"""Recompute the evidence against the saved delivery, without running any worker."""

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.resolve()))
from adapter import grade, revision
from cases import cases

root = Path(sys.argv[1])
rows = list(map(json.loads, (root / "results.jsonl").read_text().splitlines()))
assert __debug__ and len(rows) == 96
assert {(x["task"], x["arm"]) for x in rows} == {
    (k + str(i), a) for k in cases for i in range(4) for a in "ABCD"
}
for row in rows:
    folder = root / (row["task"] + row["arm"])
    assert row == json.loads((folder / "result.json").read_text())
    assert row["attempt"] == root.name + "/" + folder.name
    assert len({r["base"] for r in rows if r["task"] == row["task"]}) == 1
    assert row["tokens"] is None and row["cost"] is None and not row["model_calls"]
    final = revision(folder / "src", row.get("answer"))
    if row["status"] == "held":
        assert not row["verified"] and final == row["base"] and not row["workers"]
        continue
    key = [row["task"], row["attempt"], final]
    assert grade(
        key, row["completed"], row["unexpected"] == [], row["test"], row["review"]
    )["verified"]
    assert row["verified"] and row["first"] and not row["rework"]
    if row["task"][:-1] in ("app", "ui"):
        for width in [375, 1280]:
            assert (
                int.from_bytes((folder / f"{width}.png").read_bytes()[16:20], "big")
                == width
            )


def summary(group):
    good = [x for x in group if x["verified"]]
    return {
        "cells": len(group),
        "passed": len(good),
        "held": len(group) - len(good),
        "fallback": sum(bool(x["plan"]["reason"]) for x in good),
        "handoffs": sum(x["handoffs"] for x in group),
        "medians_passed": {
            k: round(statistics.median(x[k] for x in good), 5) if good else None
            for k in ["usable_s", "cpu_s", "peak_kib", "bytes"]
        },
        "cost_per_verified": None,
    }


out = {
    "all": summary(rows),
    "arms": {a: summary([x for x in rows if x["arm"] == a]) for a in "ABCD"},
    "tasks": {k: summary([x for x in rows if x["task"][:-1] == k]) for k in cases},
    "reasons": dict(Counter(reason for x in rows for reason in x["plan"]["reason"])),
}
print(json.dumps(out, indent=2))
