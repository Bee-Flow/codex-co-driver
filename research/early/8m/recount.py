"""Independent standard-library scoring. Ignore all requested ranks."""

import json, hashlib, collections
from pathlib import Path

L = Path("../phase8l.m6n6UzqJ")
pairs = [("gpt-6.2-sol", x) for x in ("low", "medium", "high")] + [
    ("gpt-6.3-astra", "high")
]


def tier(d):
    pair = d.get("observed_model"), d.get("observed_effort")
    return pairs.index(pair) if d.get("received") and pair in pairs else -1


def source():
    bank = Path("../upstream/TwinRouterBench/data/static/question_bank.jsonl")
    assert (
        hashlib.sha256(bank.read_bytes()).hexdigest()
        == "5b4f90c24643b214a9b0f26bf4e05afc742554262f4ef405e0b3b4a4cce503f4"
    )
    rr = sorted(
        [x for x in map(json.loads, bank.open()) if x["benchmark"] == "swebench"],
        key=lambda x: (x["instance_id"], x["step_index"]),
    )
    assert len({x["id"] for x in rr}) == 336
    folds = json.loads((L / "folds.json").read_text())
    ids = [g for f in folds[1:] for g in f["test"]]
    assert len(ids) == len(set(ids)) == 40
    return rr, folds


def archived():
    records = {}
    for key, r in map(json.loads, (L / "receipts.jsonl").open()):
        if r is None:
            assert key not in records
        else:
            assert records[key] is None
        records[key] = r
    assert len(records) == 7179 and all(records.values())
    return records


def diagnostic():
    rows, fs = source()
    rec = archived()
    c = collections.Counter()
    old = None
    for i, x in enumerate(rows):
        g = x["instance_id"]
        fold = next(j for j in range(1, 6) if g in fs[j]["test"])
        q = tier(rec[f"{fold}/seq/L/{i}"])
        y = x["target_tier_id"]
        assert q >= 0
        c.update(steps=1, exact=q == y, sufficient=q >= y)
        if old != g:
            assert x["step_index"] == 1
            c.update(first=q == y, tasks=1)
        else:
            assert x["step_index"] == rows[i - 1]["step_index"] + 1
            prev = rows[i - 1]["messages"]
            assert len(prev) < len(x["messages"]) and x["messages"][: len(prev)] == prev
            c.update(
                edges=1,
                changes=u != y,
                correct=u != y and q != p and q == y,
                both=u == p and u != y and q == y,
                extra=p == y and p != q,
                down=u > y,
                correct_down=u > y and q != p and q == y,
                opportunity=p > y,
                reduced=q < p,
                enough=y <= q < p,
                low=q < p and q < y,
            )
            if p == 3:
                c.update(astra=1, lower=y < 3)
                if q < 3:
                    c.update(
                        attempt=1,
                        safe=q >= y,
                        unsafe=q < y,
                        hit=q == y,
                        cap_safe=y <= 2,
                        cap_low=y > 2,
                        cap_hit=y == 2,
                    )
        old, p, u = g, q, y
    print(json.dumps(dict(completed=len(rec), **c), indent=2))
    assert list(c.values()) == [
        336,
        199,
        308,
        17,
        40,
        296,
        168,
        32,
        15,
        9,
        84,
        9,
        104,
        33,
        24,
        9,
        225,
        91,
        28,
        20,
        8,
        12,
        24,
        4,
        6,
    ]


if __name__ == "__main__":
    diagnostic()
