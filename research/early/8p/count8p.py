"""Independent audit of registrations, fixed predecessors and component responses."""

import collections, gzip, json, sys, hashlib, math
from pathlib import Path

C = collections.Counter
arms = "Cap BVWR BVR W1 Wait P".split()


def digest(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()


def recount(path):
    if path == "trial.gz":
        assert Path("completed").read_text() == digest(Path(path).read_bytes().hex())
        assert Path("started").read_text() == digest(Path("frozen.sha256").read_text())
        labels = []
        for line in Path("cases.txt").read_text().splitlines():
            if line.startswith("#"):
                continue
            meta, *turns = line.split("|")
            for j, t in enumerate(turns):
                labels.append((*meta.split(), j, int(t[0])))
        assert len(labels) == 138
    totals = collections.defaultdict(C)
    cache, prev, ref, labels_seen, source = {}, {}, {}, {}, {}
    obs = set()
    for r in map(json.loads, gzip.open(path)):
        mode, arm, i, task, lang = (r[k] for k in ("mode", "arm", "i", "task", "lang"))
        key = mode, arm, i
        assert key not in obs and arm in arms and mode in ("fixed", "own")
        obs.add(key)
        p, q, u, y = (r[k] for k in ("prev", "q", "old", "y"))
        assert r["error"] is None and 0 <= q <= 3 and 0 <= y <= 3
        assert labels_seen.setdefault(i, (task, u, y)) == (task, u, y)
        if path == "trial.gz":
            assert labels[i] == (lang, r["project"], task, r["scenario"], r["slot"], y)
        if mode == "fixed":
            assert ref.setdefault(i, r["key"]) == r["key"]
            assert prev.get(("Cap", task, i - 1), (-1, -1)) == (p, u)
        else:
            assert prev.get((arm, task, i - 1), (-1, -1)) == (p, u)
            prev[arm, task, i] = q, y
        c = totals[lang + "/" + mode + "/" + arm]
        if path != "bank.gz":
            t = r["receipt"]
            assert (
                t["simulated"]
                and t["received"]
                and t["provider"] is t["actual_effort"] is None
            )
            assert r["request"] == [
                "gpt-6.3-astra" if q == 3 else "gpt-6.2-sol",
                ("low", "medium", "high", "high")[q],
            ]
            assert t["actual_model"] == r["request"][0] and r["state"]["previous"] == q
            assert t["executed_switch"] == (p >= 0 and (p == 3) != (q == 3))
        else:
            assert "receipt" not in r and "request" not in r
        sol = 0 <= p < 3
        c.update(
            n=1,
            sol=sol,
            need=sol and y == 3,
            hit=sol and q == y == 3,
            fp=sol and q == 3 and y < 3,
            sufficient=q >= y,
            exact=q == y,
            wrong_astra=q == 3 and y < 3,
            changes=u >= 0 and u != y,
            direction=u >= 0 and q == y and (q - p) * (y - u) > 0,
            model=p >= 0 and (p == 3) != (q == 3),
            effort=sol and q < 3 and p != q,
            miss=y == 3 and q != 3,
        )
        expected = "" if arm == "Cap" else "RV" if arm == "BVR" else "RWV"
        if p < 0:
            expected = expected.replace("V", "")
        assert "".join(r["steps"]) == expected
        z = r["b"]
        for k, step in r["steps"].items():
            assert z == step["before"]
            z = step["after"]
            assert len(step["calls"]) == (2 if k == "R" else 1)
            c[k + "Changed"] += int(z != step["before"])
            for call in step["calls"]:
                v = call["output"]
                c[k] += 1
                if k == "R":
                    assert v["calls"] == int(not v["hit"]) and 0 < v["tokens"] <= 512
                    e = list(map(math.exp, v["logits"]))
                    assert abs(e[0] / sum(e) - v["score"]) < 1e-6
                    obsvalue = v["sha"], v["logits"]
                    if v["hit"]:
                        assert cache[v["key"]] == obsvalue
                    else:
                        cache[v["key"]] = obsvalue
                    c.update(forwards=v["calls"], reuse=v["hit"])
                elif k == "W":
                    assert (
                        v["step"] == "Done"
                        and v["algorithm"] == "stage_router"
                        and v["selected_model_ids"]
                    )
                    c["W_" + step["kind"]] += 1
                else:
                    assert (
                        v["CurrentModel"] == call["session"]["Session"]["PreviousModel"]
                    )
                    assert v["BaseSelectedModel"] == call["session"]["Base"]
                    assert v["SelectedModel"] in ("Sol", "Astra") and (
                        v["CandidateTraces"] or v["HardLocked"]
                    )
        if arm in ("BVWR", "P", "W1", "Wait"):
            assert source.setdefault(r["key"], z) == z
        if arm in ("P", "Wait", "W1") and sol and z == 3:
            g = r["gate"]
            assert q == (3 if g["allow"] else g["sol"]) and g["sol"] in range(3)
            c["veto"] += int(q != 3)
        else:
            assert q == z and "gate" not in r
    n = {"trial.gz": 138, "bank.gz": 336, "demo.gz": 3}[path]
    assert set(labels_seen) == set(range(n)) and len(obs) == n * 12
    return totals


if __name__ == "__main__":
    out = {}
    for path in sys.argv[1:] or ["bank.gz", "trial.gz"]:
        out.update(recount(path))
    print(json.dumps(out, sort_keys=True, indent=2))
