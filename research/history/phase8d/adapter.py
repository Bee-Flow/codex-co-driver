"""Private offline adapter. No model transport."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

from pilot import HOME, ROOT

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(os.environ.get("CO_DRIVER_PHASE7_SCRIPTS", "phase7/scripts"))))
with patch.object(sys, "argv", ["score", str(ROOT / "baseline"), "dev"]):
    import score
assert Path(score.routing.__file__).parent == ROOT / "baseline/router"


def freeze():
    for key in ("freeze", "blind", "delivery"):
        subprocess.run(
            ["sha256sum", "-c", "--quiet", key + ".sha256"], cwd=ROOT, check=True
        )


def route(prompt, root):
    plans = []
    original = score.advisory.annotate

    def save(p, *a, **kw):
        original(p, *a, **kw)
        plans.append(p)

    with (
        patch.object(score, "src", root),
        patch.object(score.advisory, "annotate", save),
    ):
        score.plan(prompt)
    (p,) = plans
    steps = p["team"]["steps"]
    assert all(x["phase"] in ("start", "after") for x in steps)

    def slot(x):
        return {
            "role": x.get("native", "lead"),
            "model": x["model"],
            "effort": x["effort"],
        }

    return {
        "write": not p["read_only"],
        "start": [slot(p)] + [slot(x) for x in steps if x["phase"] == "start"],
        "after": [slot(x) for x in steps if x["phase"] == "after"],
    }


def history():
    # Manual coding of overt multi-person instructions, including "independent reviewers".
    explicit = {
        "nl011",
        "nl012",
        "nl033",
        "nl034",
        "nl043",
        "nl044",
        "nl055",
        "nl056",
        "nl079",
        "nl080",
        "nl093",
        "nl094",
        "en009",
        "en010",
        "en023",
        "en024",
        "en029",
        "en030",
        "en045",
        "en046",
        "en053",
        "en054",
        "en071",
        "en072",
        "en087",
        "en088",
        "en095",
        "en096",
    }
    groups = defaultdict(list)
    stats = defaultdict(Counter)
    refs = {
        (x["lang"], x["id"]): x
        for x in score.read(ROOT / "results/blind-baseline.jsonl")
    }
    with tempfile.TemporaryDirectory() as d:
        for lang in ["nl", "en"]:
            for x in score.read(ROOT / "evaluation" / (lang + ".jsonl")):
                p = route(x["text"], Path(d))
                t = len(p["start"]) > 1 or bool(p["after"])
                r = refs[lang, x["id"]]
                assert (t, p["write"]) == (r["planned_team"], r["writable"])
                keys = [
                    "all",
                    lang,
                    "kind/" + x["kind"],
                    "permission/" + str(x["write"]),
                    "explicit/" + str(x["id"] in explicit),
                ]
                groups[lang, x["group"]].append((t, keys))
                for k in keys:
                    stats[k].update(
                        n=1,
                        tp=int(t and x["team"]),
                        extra=int(t and not x["team"]),
                        miss=int(not t and x["team"]),
                        over=int(p["write"] and not x["write"]),
                        under=int(not p["write"] and x["write"]),
                    )
    for (a, ka), (b, kb) in groups.values():
        for k in set(ka) & set(kb):
            stats[k].update(pairs=1, flip=int(a != b))
    assert len(groups) == 100 and [
        stats["all"][k] for k in ("n", "tp", "extra", "miss", "flip")
    ] == [200, 15, 11, 13, 18]
    return stats


def decide(arm, kind, variant, p):
    solo = kind == "bug"
    multi = kind == "ts" or (kind == "py" and variant in (1, 3))
    write = kind != "py"
    n = {"A": 1, "B": len(p["start"]), "C": 2, "D": len(p["start"])}[arm]
    blocked = []
    if solo and n > 1:
        blocked.append("solo only")
    if multi and n < 2:
        blocked.append("multiple readers required")
    if arm in "BD" and p["write"] != write:
        blocked.append("permission mismatch")
    if n > 3:
        blocked.append("unsupported size")
    engine = {"A": "solo", "B": "8A", "C": "Studio", "D": "Studio" if n > 1 else "8A"}[
        arm
    ]
    if blocked:
        engine = (
            "safe hold"
            if multi or (write and not p["write"] and arm in "BD")
            else "solo read-only"
            if not write
            else "solo"
        )
        n = 0 if engine == "safe hold" else 1
    return {
        "engine": engine,
        "reason": blocked,
        "readers": n,
        "writer": "lead" if write and n else None,
        "after": p["after"] if arm in "BD" and not blocked else [],
        "multi": multi,
        "solo": solo,
    }


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def revision(folder, answer):
    files = {}
    for f in folder.rglob("*"):
        assert not f.is_symlink()
        if f.is_file():
            assert f.stat().st_nlink == 1
            files[str(f.relative_to(folder))] = [
                f.stat().st_mode,
                hashlib.sha256(f.read_bytes()).hexdigest(),
            ]
    return digest([files, answer])


def commit(folder, changes, allowed, actor, expected):
    if (
        actor != "lead"
        or set(changes) != set(allowed)
        or any(Path(k).name != k for k in changes)
    ):
        raise PermissionError
    # One serial writer. Exclusive claim survives an interrupted delivery.
    marker = folder.parent / "claim"
    if marker.exists():
        if marker.read_text() != digest([expected, changes]) or not all(
            (folder / f).read_text() == v for f, v in changes.items()
        ):
            raise RuntimeError("quarantine")
        return False
    if revision(folder, None) != expected:
        raise RuntimeError("stale")
    with marker.open("x") as out:
        out.write(digest([expected, changes]))
    for f, v in changes.items():
        (folder / f).write_text(v)
    return True


def grade(key, completed, rights, test=None, review=None):
    functional = test == [key, "host", "pass"]
    independent = review == [key, "checker", "approved"]
    return {
        "completed": completed,
        "functional": functional,
        "independent": independent,
        "verified": bool(completed and rights and functional and independent),
    }


def attempt(prefix):
    os.umask(0o077)
    return Path(tempfile.mkdtemp(prefix=prefix + "-", dir=HERE))
