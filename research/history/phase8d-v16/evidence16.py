"""Cross-check release, installation and the saved dry-run decisions."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
import check16

src = root / "microsoft-v1.6"
app = (root / "runtime/app").resolve(strict=True)
assert __debug__ and app.is_relative_to((root / "runtime").resolve())


def git(*args):
    return (
        subprocess.check_output(["git", "--no-optional-locks", "-C", src, *args])
        .decode()
        .strip()
    )


assert git("rev-parse", "HEAD") == git("rev-parse", "v1.6^{commit}") == check16.PIN
assert not git("status", "--porcelain")
files = git("ls-files", "-z").split("\0")[:-1]
shared = [f for f in files if (app / f).is_file() and (src / f).is_file()]
assert all(
    (app / f).resolve().is_relative_to(app)
    and (src / f).read_bytes() == (app / f).read_bytes()
    for f in shared
)
assert {
    "agensh/cli.py",
    "agensh/team.py",
    "core/agent/codex/config.py",
    "core/agent/harness_config.py",
    "agensh/skill/skill_pack.py",
} <= set(shared)
check16.verify(app)
ref = json.loads((root / "offline.json").read_text())
actual = json.loads((root / "run01/installed.json").read_text())
assert actual == dict(ref, source="installed")
rows = list(
    map(json.loads, (Path(sys.argv[1]) / "plans.jsonl").read_text().splitlines())
)
assert len({(x["cohort"], x["task"]) for x in rows}) == len(rows) == 224
for x in rows:
    assert x["dispatch"] is False and x["route"] == "8A"
    slots = x["start"]
    assert slots[0]["role"] == "lead" and sum(s["role"] == "lead" for s in slots) == 1
    if len({s["effort"] for s in slots}) > 1:
        assert x["effective"] is None and x["reason"] == "mixed_effort_unsupported"
    else:
        assert x["reason"] == (
            "solo_no_team" if len(slots) == 1 else "unverified_permissions"
        )
        for i, (s, e) in enumerate(zip(slots, x["effective"], strict=True)):
            assert s["slot"] == e["slot"] == f"cc8d-worker{i + 1}"
            assert (
                s["model"]
                == e["model"]
                == x["agent_models"].get(f"worker{i + 1}", slots[0]["model"])
            )
            assert (
                s["effort"] == e["effort"]
                and e["tools"] == "all"
                and e["sandbox"] == "danger-full-access"
            )
for group, stats in actual["results"].items():
    group_rows = [x for x in rows if x["cohort"] == group]
    assert len(group_rows) == stats["tested"]
    assert sum(len(x["after"]) for x in group_rows) == stats["separate_late_steps"]
    for n in (1, 2, 3):
        assert sum(len(x["start"]) == n for x in group_rows) == stats[f"workers_{n}"]
print(
    json.dumps(
        {
            "commit": check16.PIN,
            "tag": "v1.6",
            "release_files": len(files),
            "installed_overlap_equal": len(shared),
            "not_installed": sorted(set(files) - set(shared)),
            "plans": len(rows),
            "routes": dict(Counter(x["reason"] for x in rows)),
        },
        indent=2,
    )
)
