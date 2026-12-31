"""Second counter. Standard library only, no policy or scoring imports."""

import collections, gzip, json, hashlib, math
from pathlib import Path

C = collections.Counter
arms = "Cap 8N B BV BW BR BVW BVR BWR BVWR".split()


def recount():
    assert (
        hashlib.sha256(
            json.dumps(Path("sealed.gz").read_bytes().hex()).encode()
        ).hexdigest()
        == Path("completed").read_text()
    )
    totals = collections.defaultdict(C)
    for path in ["history.gz", "capfixed.gz", "sealed.gz"]:
        cache = {}
        keys = set()
        ref = {}
        last = {}
        for r in map(json.loads, gzip.open(path)):
            arm = r["arm"]
            mode = r.get("lang", "old") + "-" + r["mode"]
            i = r["i"]
            key = mode, i, arm
            assert key not in keys and arm in arms
            keys.add(key)
            p, q, u, y = [r[k] for k in ("prev", "q", "old", "y")]
            assert not r["error"] and q in range(4)
            assert (p < 0) == (u < 0)
            if r["mode"] in ("seq", "own"):
                k = (arm, r["task"], r.get("topic"))
                assert last.get(k, (-1, -1)) == (p, u)
                last[k] = (q, y)
            else:
                assert ref.setdefault((mode, i), r["key"]) == r["key"]
            if path == "sealed.gz":
                t = r["receipt"]
                assert (
                    t["received"]
                    and t["simulated"]
                    and t["actual_effort"] is None
                    and t["provider"] is None
                )
                assert r["request"] == [
                    ("gpt-6.3-astra" if q == 3 else "gpt-6.2-sol"),
                    ["low", "medium", "high", "high"][q],
                ]
                assert (
                    t["actual_model"] == r["request"][0] and r["state"]["previous"] == q
                )
                assert t["executed_switch"] == (
                    r["prior_thread"] >= 0 and (r["prior_thread"] == 3) != (q == 3)
                )
            else:
                assert not r["executed"]
            c = totals[mode + "/" + arm]
            change = u >= 0 and u != y
            hit = change and p != q and q == y
            c.update(
                n=1,
                exact=q == y,
                enough=q >= y,
                under=q < y,
                start_under=u < 0 and q < y,
                requested=change,
                destination=hit,
                direction=hit and (q - p) * (y - u) > 0,
                both=hit and u == p,
                model=p >= 0 and (p == 3) != (q == 3),
                effort=p >= 0 and p != q and max(p, q) < 3,
                astra=q == 3,
                unnecessary=0 <= p < 3 and q == 3 and y < 3,
                needed=0 <= p < 3 and y == 3,
                up=0 <= p < 3 and y == q == 3,
                down=p == 3 and y <= q < 3,
                low=p == 3 and q < y,
            )
            if i == 39 and mode == "old-seq" and arm in ("Cap", "8N"):
                assert (u, y, p, q) == (1, 2, 3, 2)
            steps = r["steps"]
            expected = set(arm) & set("VWR")
            if p < 0:
                expected.discard("V")
            assert set(steps) == expected
            z = r["b"]
            for name, a in steps.items():
                assert a["before"] == z
                z = a["after"]
                for call in a["calls"]:
                    out = call["output"]
                    if name == "R":
                        assert 0 < out["tokens"] <= 512 and out["calls"] == int(
                            not out["hit"]
                        )
                        v = out["logits"]
                        assert (
                            abs(math.exp(v[0]) / sum(map(math.exp, v)) - out["score"])
                            < 1e-6
                        )
                        if out["hit"]:
                            assert cache[out["key"]] == (out["sha"], v)
                        else:
                            cache[out["key"]] = (out["sha"], v)
                        c.update(forwards=out["calls"], hits=out["hit"])
                    elif name == "V":
                        assert (
                            out["CurrentModel"]
                            == call["session"]["Session"]["PreviousModel"]
                        )
                        assert (
                            out["SelectedModel"] in ("Sol", "Astra")
                            and out["CandidateTraces"]
                        )
                    else:
                        assert (
                            out["algorithm"] == "stage_router"
                            and out["step"] == "Done"
                            and out["selected_model_ids"]
                        )
            assert z == q
        assert (
            len(keys)
            == {"history.gz": 6720, "capfixed.gz": 3360, "sealed.gz": 3200}[path]
        )
    assert len(totals) == 70
    for a, v in zip(arms[:2], [(312, 195, 30, 29, 14), (309, 195, 34, 33, 16)]):
        c = totals["old-seq/" + a]
        assert (
            tuple(c[k] for k in ("enough", "exact", "destination", "direction", "both"))
            == v
        )
    return totals


if __name__ == "__main__":
    print(json.dumps(recount(), sort_keys=True, indent=2))
