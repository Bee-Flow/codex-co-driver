import json, sys

sys.path.insert(0, ".")
from transitions import ok
import numpy as np

d = {k: v for k, v in map(json.loads, open("receipts.jsonl")) if v}
old = dict(map(json.loads, open("../phase8k.Eful6dHl/observations.jsonl")))


def interval(vals):
    a = np.asarray(vals)
    idx = np.random.default_rng(812).integers(len(vals), size=(5000, len(vals)))
    b = a[idx].sum(1)
    b = b[b[:, 1] != 0]
    return [
        a[:, 0].sum().item(),
        a[:, 1].sum().item(),
        *np.round(np.percentile(100 * b[:, 0] / b[:, 1], [2.5, 97.5]), 3),
    ]


out = {}
for ref in ["K2", "empty", "shuffled"]:
    diffs = []
    pairs = []
    for name, a, b, seq, targets, *extra in json.load(open("fresh.json")):
        hits = []
        wins = []
        for mode in ["real", ref]:
            success = [
                [
                    ok(d[f"fresh/{mode}/{s}/{name}/{i}"]["rank"], t)
                    for i, t in enumerate(targets)
                ]
                for s in [1, 2]
            ]
            hits.append(sum(all(v) for v in zip(*success)))
            eligible = [
                i
                for i in range(1, len(seq))
                if not extra and targets[i - 1] != targets[i]
            ]
            wins.append(sum(row[i - 1] and row[i] for i in eligible for row in success))
        pairs.append((hits[0] - hits[1], len(seq)))
        if eligible:
            diffs.append((wins[0] - wins[1], 2 * len(eligible)))
    out[ref] = dict(wording=interval(pairs), evidence=interval(diffs))
tasks = list(map(json.loads, open("../local.jsonl")))
for a in ["K2", "K2+guard"]:
    groups = {}
    for x in tasks:
        if x["kind"] == "nl":
            continue
        for i, t in enumerate(x["turns"]):
            if t.get("manual"):
                continue
            pair = [d[f"local/L/{x['id']}/{i}"], old[f"local/{a}/{x['id']}/{i}"]]
            u = groups.setdefault(x["family"], [0, 0])
            u[0] += int(ok(pair[0]["rank"], t["level"])) - int(
                ok(pair[1]["rank"], t["level"])
            )
            u[1] += 1
    out["local-" + a] = interval(list(groups.values()))
from score_j import scope

h = {(k, i): r for a, k, i, r in map(json.loads, open("../raw.jsonl")) if a == "H2"}
groups = {}
for x in tasks:
    for i, t in enumerate(x["turns"]):
        g = t.get("goal")
        if not g or x["kind"] == "nl":
            continue
        w = t["write"]
        action = (
            "execute"
            if w
            else "defer"
            if x["kind"] == "later"
            else "research"
            if g in ("research", "test")
            else "answer"
        )
        u = groups.setdefault(x["family"], [0, 0])
        for sign, r in [(1, d[f"local/L/{x['id']}/{i}"]), (-1, h[x["id"], i])]:
            goal = r.get("goal") if sign < 0 else r["goals"][r["first_action_index"]]
            u[0] += sign * int(
                ("edit" if goal == "change" else goal) == g
                and action == r["next_action"]
                and scope(r, w, t["text"])
            )
        u[1] += 1
out["joint-H2"] = interval(list(groups.values()))
print(json.dumps(out, indent=2))
