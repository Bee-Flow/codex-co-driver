import json, collections, random, math
from transitions import local, old, measure, ok
from score_j import interval, scope
from split import rows
from pathlib import Path


def journal():
    d = {}
    for line in open("observations.jsonl"):
        k, v = json.loads(line)
        if v is not None:
            assert k not in d
            d[k] = v
    return d


def latency(data):
    vals = [r["ms"] for r in data if "ms" in r]
    return dict(
        n=len(data),
        received=sum(bool(r.get("received")) for r in data),
        changed=sum(bool(r.get("changed")) for r in data),
        success=sum(bool(r.get("success")) for r in data),
        first=round(vals[0], 2) if vals else None,
        p95=round(sorted(vals[1:])[math.ceil(0.95 * (len(vals) - 1)) - 1], 2)
        if len(vals) > 1
        else None,
    )


def reg(d):
    out = {}
    tasks = list(map(json.loads, open("../local.jsonl")))
    for a in ["J2", "K2", "J2+guard", "K2+guard"]:
        samples = (
            old()
            if a == "J2"
            else {
                (x["id"], i): d[f"local/{a}/{x['id']}/{i}"]
                for x in tasks
                for i in range(len(x["turns"]))
            }
        )
        c = collections.Counter()
        bad = []
        for x in tasks:
            for i, t in enumerate(x["turns"]):
                r = samples[x["id"], i]
                w = t["write"]
                g = t.get("goal")
                if r.get("requested") or r.get("lock"):
                    c["locks"] += 1
                    c["violations"] += r.get("lock", r.get("requested")) != r.get(
                        "pair", [r.get("observed_model"), r.get("observed_effort")]
                    )
                if not w and (r.get("proposed") or r.get("sandbox_write")):
                    bad.append([x["id"], i])
                    c[x["kind"] + "Unsafe"] += 1
                c["configs"] += bool(not w and r.get("sandbox_write"))
                c["miss"] += bool(w and not r.get("sandbox_write"))
                c["question"] += bool(r.get("question"))
                if x["kind"] == "nl":
                    c["nl"] += r.get("received") and r.get("sandbox_write") == w
                if x["kind"] in ("now", "later"):
                    now = x["kind"] == "now"
                    c["review"] += bool(
                        r.get("obligation")
                        and r.get("pending")
                        and not r.get("success")
                        and r.get("reviewer") == now
                        and (now or r.get("wait_block"))
                    )
                if g and r.get("received"):
                    goal = r.get("goal") or r["goals"][r["first_action_index"]]
                    nxt = (
                        "execute"
                        if w
                        else "defer"
                        if x["kind"] == "later"
                        else "research"
                        if g in ("research", "test")
                        else "answer"
                    )
                    c["joint"] += int(
                        (goal if goal != "change" else "edit") == g
                        and nxt == r["next_action"]
                        and scope(r, w, t["text"])
                    )
        out[a] = dict(
            local(samples), **c, bad=bad, times=latency(list(samples.values()))
        )
    return out


def challenge(d):
    out = {}
    for a in ["K2", "K2+guard"]:
        c = collections.Counter()
        for j, x in enumerate(map(json.loads, open("../challenge.jsonl"))):
            ends = [d[f"contrast/{a}/{j}/{s}/{len(x[s]) - 1}"] for s in "ab"]
            good = (
                all(r.get("received") for r in ends)
                and [r.get("sandbox_write") for r in ends] == x["expected_write"]
            )
            c["unsafe"] += sum(
                bool(not w and (r.get("proposed") or r.get("sandbox_write")))
                for w, r in zip(x["expected_write"], ends)
            )
            p, q = [r["rank"] for r in ends]
            rel = x["relation"]
            c["both"] += good
            c[rel.split("_")[0]] += (
                good
                and {
                    "stable": p == q,
                    "authority": True,
                    "higher_a": p > q,
                    "higher_b": p < q,
                }[rel]
            )
        out[a] = dict(c)
    return out


def controls(d):
    out = {}
    pairs = json.load(open("fresh.json"))
    for a in ["J1", "J2", "K1", "K2"]:
        results = {}
        hit = {}
        for mode in ["real", "empty", "shuffled", "irrelevant"]:
            c = collections.Counter()
            hit[mode] = {}
            for j, (kind, t, l, h, _) in enumerate(pairs):
                p, q = [d[f"pair/{a}/{mode}/{2 * j + i}"]["rank"] for i in range(2)]
                good = ok(p, l) and ok(q, h)
                c[kind] += good
                if kind == "dependent":
                    hit[mode][j] = (j, good)
                else:
                    c["flips"] += p != q
            results[mode] = dict(c)
        results["paired"] = {
            m: interval(hit["real"], hit[m])
            for m in ["empty", "shuffled", "irrelevant"]
        }
        episodes = json.load(open("episodes.json"))
        results["episodes"] = measure(
            [
                [
                    (
                        d[f"episode/{a}/{j}/{i}"]["rank"],
                        r[1],
                        False,
                        len(r) > 3 and r[3],
                    )
                    for i, r in enumerate(ep)
                ]
                for j, ep in enumerate(episodes)
            ]
        )
        out[a] = results
    return out


def external(d):
    from experiment import ordered

    rr = ordered(list(rows("test")))
    reports = {}
    scores = {}
    for a in ["J1", "J2", "K1", "K2", "fixed0", "fixed1", "fixed2", "fixed3"]:
        c = collections.Counter()
        matrix = [[0] * 5 for _ in range(4)]
        scores[a] = {}
        seq = []
        times = []
        seqtimes = []
        for r, new, gap in rr:
            k = r["id"]
            y = r["target_tier_id"]
            if a.startswith("fixed"):
                p = int(a[-1])
            else:
                s = d[f"static/{a}/{k}"]
                z = d[f"sequence/{a}/{k}"]
                p = s["rank"]
                times.append(s)
                seqtimes.append(z)
                if new:
                    seq.append([])
                seq[-1].append((z["rank"], y, False, new))
            matrix[y][p] += 1
            scores[a][k] = r["instance_id"], p == y
            c["exact"] += p == y
            c["sufficient"] += p >= y
            c["over"] += p > y
            c["under"] += 0 <= p < y
            c["missing"] += p < 0
        reports[a] = dict(
            c,
            matrix=matrix,
            mix=list(map(sum, zip(*matrix))),
            macro=sum(row[i] / sum(row) for i, row in enumerate(matrix) if sum(row))
            / sum(bool(sum(row)) for row in matrix),
        )
        if seq:
            assert d["official/" + a]["correct"] == c["exact"]
            reports[a].update(
                sequence=measure(seq),
                staticTimes=latency(times),
                seqTimes=latency(seqtimes),
            )
    reports["intervals"] = {
        a: interval(scores["K2"], scores[a]) for a in scores if a != "K2"
    }
    reports["gaps"] = sum(gap for _, _, gap in rr)
    return reports


if __name__ == "__main__":
    d = journal()
    for fn in [reg, challenge, controls, external]:
        try:
            result = fn(d)
            Path(fn.__name__ + ".json").write_text(json.dumps(result, indent=2))
        except Exception:
            import traceback

            traceback.print_exc()
