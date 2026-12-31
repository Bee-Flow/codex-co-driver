"""Private 8D compatibility probe. Runs no model turns. Never changes 8A or 8C."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
HOME = Path.home()
ROOT = Path(os.environ.get("CO_DRIVER_PHASE8B", "root")).resolve()
STUDIO = Path(os.environ.get("CO_DRIVER_STUDIO", "studio")).resolve()
AG = Path(os.environ.get("CO_DRIVER_AGENSH", "ag")).resolve()
DISK = Path(os.environ.get("CO_DRIVER_DISK_HELPER", "disk")).resolve()


def checked(args, **kw):
    return subprocess.run(
        args, text=True, capture_output=True, check=True, **kw
    ).stdout.strip()


def aggregate(samples):
    # 8A is the frozen baseline. Never import development code from 8C.
    src = ROOT / "baseline/router"
    sys.path.insert(0, str(Path(os.environ.get("CO_DRIVER_PHASE7_SCRIPTS", "phase7/scripts"))))
    with patch.object(sys, "argv", ["score", str(ROOT / "baseline"), "dev"]):
        import score as s
    if Path(s.routing.__file__).resolve().parent != src:
        raise RuntimeError("Unexpected router")
    original = s.advisory.annotate
    plans = []
    observed = Counter()
    groups = defaultdict(list)

    def capture(p, *args, **kwargs):
        original(p, *args, **kwargs)
        capture.plan = p

    records = s.read(ROOT / "results/blind-baseline.jsonl")
    lookup = {(r["lang"], r["id"]): r for r in records}
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(s.advisory, "annotate", capture),
    ):
        # The offline evaluator normally passes its code directory as the workspace.
        s.src = Path(temp)
        for lang in ("nl", "en"):
            for row in s.read(ROOT / "evaluation" / (lang + ".jsonl")):
                capture.plan = None
                # score.plan stubs advisory.worker.ask with a timeout. No external inference.
                s.plan(row["text"])
                plan = capture.plan
                ref = lookup[lang, row["id"]]
                steps = plan["team"]["steps"]
                team = bool(steps)
                write = not plan["read_only"]
                if (team, write) != (ref["planned_team"], ref["writable"]):
                    raise RuntimeError(
                        "Frozen reference mismatch, check local catalog and mount"
                    )
                groups[lang, row["group"]].append((team, row["team"]))
                observed["correct_team" if row["team"] else "extra_team"] += int(team)
                observed["missed_team"] += int(row["team"] and not team)
                observed["team_and_write"] += int(team and write)
                observed["team_read_only"] += int(team and not write)
                # Never turn a later reviewer into a parallel worker.
                assert all(step["phase"] in {"start", "after"} for step in steps)
                members = [plan, *(t for t in steps if t["phase"] == "start")]
                roster = [{"model": t["model"], "effort": t["effort"]} for t in members]
                plans.append(roster)
                if not write and len(members) == len(steps) + 1:
                    samples.setdefault(len(members), roster)
                observed["separate_late_steps"] += sum(
                    t["phase"] == "after" for t in steps
                )
    assert len(plans) == len(lookup) == 200 and len(groups) == 100
    assert all(len(g) == 2 and g[0][1] == g[1][1] for g in groups.values())
    observed["unstable_pairs"] = sum(g[0][0] != g[1][0] for g in groups.values())
    observed["unstable_team_pairs"] = sum(
        g[0][1] and g[0][0] != g[1][0] for g in groups.values()
    )
    rosters = json.loads(
        checked(
            [
                "node",
                "--no-warnings",
                "--experimental-strip-types",
                str(HERE / "roster.mjs"),
            ],
            input=json.dumps(plans),
        )
    )
    assert rosters == [len(p) for p in plans]
    assert sorted(samples) == [1, 2, 3]
    return dict(
        observed, roster_sizes=dict(Counter(rosters)), matched_reference=len(plans)
    )


def compose_check():
    sys.path.insert(0, str(STUDIO))
    import native_stack

    results = {}
    for n in (1, 2, 3):
        with tempfile.TemporaryDirectory(prefix="cc8d-compose-") as root:
            stack = native_stack.Stack(root, n)
            config = json.loads(stack.file.read_text())
            services = config["services"]
            assert config["networks"]["default"]["internal"] is True
            assert not any(
                s.get("ports") or s.get("privileged") or s.get("network_mode") == "host"
                for s in services.values()
            )
            assert sum(s.startswith("studio-worker") for s in services) == n
            stack.compose("config", "--quiet")
            results[n] = {
                "services": len(services),
                "internal": True,
                "published_ports": 0,
            }
    return results


def preflight(target):
    result = json.loads(checked([sys.executable, "-I", "-B", str(DISK), str(target)]))
    print("Disk", target, result.get("status"), flush=True)
    if result.get("status") not in {"ok", "watch"}:
        raise RuntimeError("Check free disk space before starting services")
    return result["status"]


def run():
    if not __debug__:
        raise RuntimeError("Run without -O")
    opt = argparse.ArgumentParser(description=__doc__)
    opt.add_argument(
        "--docker",
        action="store_true",
        help="Run Studio's native integration test with scripted workers",
    )
    args = opt.parse_args()
    os.umask(0o077)
    for check in ("freeze", "blind", "delivery"):
        checked(["sha256sum", "--quiet", "-c", check + ".sha256"], cwd=ROOT)
    print(checked([sys.executable, "-I", "-B", "scripts/seal.py"], cwd=ROOT))
    print("Agensh", checked(["git", "describe", "--tags", "--always"], cwd=AG))
    samples = {}
    print("Offline 8A / roster preview", json.dumps(aggregate(samples), sort_keys=True))
    print("Compose config", json.dumps(compose_check(), sort_keys=True), flush=True)
    if not args.docker:
        return 0
    # Studio uses the local default daemon. Never try other hosts, socket overrides or sudo.
    env = {
        "HOME": str(HOME),
        "PATH": os.environ["PATH"],
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "npm_config_offline": "true",
        "npm_config_audit": "false",
    }
    if checked(["docker", "context", "show"], env=env) != "default":
        print("BLOCKED: Studio needs the local default Docker context.")
        return 2
    engine = subprocess.run(
        ["docker", "info", "--format", "{{.DockerRootDir}}"],
        env=env,
        check=False,
        text=True,
        capture_output=True,
    )
    if engine.returncode or not engine.stdout.strip().startswith("/"):
        print(
            "BLOCKED: Docker permission denied."
            if "permission denied" in engine.stderr.lower()
            else "BLOCKED: Docker engine unavailable."
        )
        return 2
    print("Preflight before starting native tests")
    paths = (HERE, Path("/tmp"), Path(engine.stdout.strip()))
    for path in paths:
        preflight(path)
    try:
        # The stock integration suite has its own lifecycle, recovery and temporary stacks.
        status = subprocess.run(
            ["npm", "run", "test:native"], cwd=STUDIO, env=env, check=False
        ).returncode
        if status:
            return status
        return subprocess.run(
            [
                "node",
                "--experimental-strip-types",
                str(HERE / "roster.mjs"),
                "--native-readonly",
            ],
            cwd=STUDIO,
            env=env,
            check=False,
            text=True,
            input=json.dumps([samples[n] for n in (1, 2, 3)]),
        ).returncode
    finally:
        for path in paths:
            preflight(path)


if __name__ == "__main__":
    sys.exit(run())
