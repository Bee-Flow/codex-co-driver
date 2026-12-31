"""Secondary check. Recover paths from packet settings and label file only."""

from pathlib import Path
import collections, gzip, json, random

records = list(map(json.loads, gzip.open("trial.gz")))
book = {(r["arm"], r["mode"], r["i"]): r for r in records}
assert len(book) == len(records) == 1656
metrics = json.load(open("results.json"))
groups = collections.defaultdict(list)
levels = [["gpt-6.2-sol", e] for e in ("low", "medium", "high")] + [
    ["gpt-6.3-astra", "high"]
]
i = 0
for line in Path("cases.txt").read_text().splitlines():
    if line.startswith("#"):
        continue
    meta, *turns = line.split("|")
    lang, project, task, scenario = meta.split()
    cases = []
    for j, t in enumerate(turns):
        label, op, text = t.split(" ", 2)
        where = {
            a: levels.index(book[a, "own", i]["request"])
            for a in ("BVWR", "P", "Wait", "Cap", "BVR", "W1")
        }
        for mode in ("own", "fixed"):
            for a in where:
                r = book[a, mode, i]
                p = -1 if not j else cases[-1][1]["Cap" if mode == "fixed" else a]
                assert p == r["prev"] and r["task"] == task and r["y"] == int(label)
                if a == "P":
                    origin = r["steps"].get("V", r["steps"]["W"])["after"]
                    if r["q"] != origin:
                        assert 0 <= p < 3 and origin == 3 and r["q"] < 3
                    if mode == "fixed":
                        assert origin == book["BVWR", mode, i]["q"]
        cases.append((int(label), where))
        i += 1
    groups[lang].append(cases)
for lang, cohort in groups.items():
    paired = []
    for cases in cohort:
        first = next((i for i, (y, _) in enumerate(cases) if y == 3), None)
        row = {}
        for arm in cases[0][1]:
            fp = sum(
                y < 3 and current[arm] == 3 and prior[arm] != 3
                for (_, prior), (y, current) in zip(cases, cases[1:])
            )
            gaps = sum(y == 3 and current[arm] != 3 for y, current in cases)
            never = first is not None and all(
                c[arm] != 3 for y, c in cases[first:] if y == 3
            )
            row[arm] = [fp, gaps, int(never)]
        paired.append(row)
    for arm in row:
        s = metrics[lang + "/own"][arm]
        obs = list(map(sum, zip(*(v[arm] for v in paired))))
        assert obs == [
            s["fp"],
            s["miss"],
            sum(z["delay"] is None for z in s["delay"].values()),
        ]
        print(lang, arm, *obs)
    # Additional exploratory paired comparison of all missed Astra labels.
    for ref in ("BVWR", "Wait"):
        rng = random.Random(818)
        delta = [v["P"][1] - v[ref][1] for v in paired]
        boot = sorted(sum(rng.choices(delta, k=len(delta))) for _ in range(10000))
        print(lang, "P minus", ref, "miss", sum(delta), boot[249], boot[9749])
