"""Cross-check TAP, worker observations, stack inventory and resource cleanup."""

import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.resolve()))
from cases import cases, initial
from guarded import empty


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def inspect_stacks(directory, expected):
    assert not (directory / "owned").exists()
    markers = sorted(directory.glob("*.closed"), key=lambda f: f.stat().st_mtime_ns)
    assert len(markers) == len(expected)
    result = []
    for marker, n in zip(markers, expected, strict=True):
        project = marker.read_text()
        assert (
            re.fullmatch("astudio[a-f0-9]{12}", project)
            and marker.stem == project
            and empty(project)
        )
        phases = list(
            map(json.loads, marker.with_suffix(".jsonl").read_text().splitlines())
        )
        assert len(phases) == 2 and len(phases[0]) == 7 and len(phases[1]) == 7 + n
        states = {x["service"]: x for x in phases[1]}
        assert all(
            x["cores"] == "4-7" and 0 < x["memory"] <= 2**31 for x in states.values()
        )
        assert all(
            states[f"studio-worker{i + 1}"]["state"] == "running" for i in range(n)
        )
        result.append(project)
    return result


def metrics(root, projects):
    if not (root / "samples.jsonl").exists():
        return None
    cpu = defaultdict(dict)
    peak = defaultdict(Counter)
    for t, p, s, u, _, m in map(
        json.loads, (root / "samples.jsonl").read_text().splitlines()
    ):
        if p in projects:
            cpu[p][s] = max(cpu[p].get(s, u), u)
            peak[p][int(t * 2)] += m
    return {
        p: {
            "cpu_s_lower_bound": sum(cpu[p].values()) / 1e6,
            "sampled_memory_mib": round(max(peak[p].values()) / 2**20, 1),
        }
        for p in cpu
    }


def verify(root):
    stock = root / "stock"
    bridge = root / "bridge"
    text = (stock / "output.log").read_text()
    assert "# pass 5" in text and "# fail 0" in text
    projects = inspect_stacks(stock, [1, 2, 2, 1, 1, 1, 1])
    workers = inspect_stacks(bridge, [1, 2, 3])
    assert len(set(projects + workers)) == 10
    tasks = json.loads((root / "plans.json").read_text())
    lines = (bridge / "output.log").read_text().splitlines()
    assert [
        int(l.split()[-1])
        for l in lines
        if l.startswith("Scripted native read-only check passed")
    ] == [1, 2, 3]
    observations = [json.loads(l) for l in lines if l.startswith("{")]
    assert len(observations) == 6
    receipts = []
    for t, p, size in zip(tasks, workers, [1, 2, 3], strict=True):
        rows = [r for r in observations if r["task"] == t["id"]]
        assert (
            len(rows) == len(t["start"]) == size and not t["write"] and not t["after"]
        )
        assert t["prompt"] == cases["py"][int(t["id"][-1])]
        rows.sort(key=lambda r: r["name"])
        for i, (job, r) in enumerate(zip(t["start"], rows, strict=True)):
            assert r["name"] == f"studio-worker{i + 1}" and r["role"] == "Custom"
            assert (
                r["profile"] == [job["model"], job["effort"]]
                and r["actualModel"] is None
            )
            assert (
                r["readonly"]
                and set(r["denied"]) == {"publish", "merge", "request_launch"}
                and not set(r["denied"]).intersection(r["tools"])
            )
            assert r["action"] == ["False", "n or None", "None"][i]
            assert r["recovery"] == (
                [None, "worker process exited 7", "worker process timeout"][i]
                if size == 3
                else None
            )
        receipts.append(
            {
                "task": t["id"],
                "attempt": root.name,
                "project": p,
                "workers": size,
                "source_and_observations": fingerprint([initial["py"], rows]),
                "native": "Answered",
                "project_changes": 0,
                "review_of_model_answer": None,
            }
        )
    measures = metrics(root, projects + workers)
    return {
        "stock_pass": 5,
        "cleaned": 10,
        "bridge": receipts,
        "samples": measures,
        "stock_ms": [float(x) for x in re.findall(r"duration_ms: ([0-9.]+)", text)][:5],
    }


if __name__ == "__main__":
    assert __debug__
    print(json.dumps(verify(Path(sys.argv[1])), indent=2))
