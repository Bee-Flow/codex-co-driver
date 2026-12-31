"""Read-only 8D regression with Microsoft's v1.6 command parser and skill pack."""

import argparse
import importlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "phase8d"
META = json.loads((HERE / "release.json").read_text())
PIN = "eab38a0f9204e42b824208620ec469575849af73"
RUNTIME = HERE / "runtime"


def verify(root):
    if META["commit"] != PIN or META["tag"] != "v1.6" or META["version"] != "1.6.0":
        raise RuntimeError("Release pin changed")
    for path, oid in META["blobs"].items():
        source = root / path
        if not source.resolve().is_relative_to(root.resolve()) or source.is_symlink():
            raise RuntimeError(path)
        got = (
            subprocess.check_output(
                ["git", "hash-object", "--stdin"], input=source.read_bytes()
            )
            .decode()
            .strip()
        )
        if got != oid:
            raise RuntimeError("Release mismatch: " + path)


def project(cli, plan, folder):
    """Model/effort transport only. No rights or task text are sent to workers."""
    members = plan["start"]
    if not 1 <= len(members) <= 3:
        raise ValueError("outside pilot size")
    model = members[0]["model"]
    effort = members[0]["effort"]
    if any(w["effort"] != effort for w in members):
        return "mixed effort"
    # The native naming convention is worker1, worker2, ... . The lead occupies one slot.
    slots = [n.removeprefix("cc8d-") for n in cli.slot_names("cc8d", len(members))]
    overrides = {
        n: m["model"]
        for n, m in zip(slots, members, strict=True)
        if m["model"] != model
    }
    cfg = folder / "profiles.py"
    cfg.write_text(
        "from agensh.skill.skill_pack import config\nconfig.for_task('cc8d-probe',agent_models="
        + repr(overrides)
        + ")\n"
    )
    argv = [
        "start",
        "--task",
        "cc8d-probe",
        "--harness",
        "codex",
        "--workers",
        str(len(members)),
        "--no-repo",
        "--request",
        "Synthetic configuration check",
        "--no-web",
        "--model",
        model,
        "--effort",
        effort,
        "--skill-config",
        str(cfg),
        "--hours",
        "0.1",
    ]
    args = cli.parser().parse_args(argv)
    cli.check_options(args)
    cli.check_task_name(args.task)
    pack = cli.pack_setup(cfg, [], [], [], args.task)
    models = pack.setup.get("agent_models") or {}
    assert models == overrides
    assert (
        args.workers == len(members)
        and args.harness == "codex"
        and args.no_repo
        and args.no_web
    )
    assert [models.get(n, args.model) for n in slots] == [m["model"] for m in members]
    assert all(m["effort"] == args.effort for m in members)
    assert len(slots) == len(members)
    # No invocation of cmd_start. The unmodified Microsoft worker has broader tools
    # than an 8A read-only helper and so this is not an authorization to dispatch.
    return "profiles" if overrides else "uniform"


def test(cli):
    import adapter
    from cases import cases

    adapter.freeze()
    historical = [
        x
        for lang in ("nl", "en")
        for x in adapter.score.read(adapter.ROOT / "evaluation" / (lang + ".jsonl"))
    ]
    refs = {
        (x["lang"], x["id"]): x
        for x in adapter.score.read(adapter.ROOT / "results/blind-baseline.jsonl")
    }
    assert len(historical) == len(refs) == 200
    output = {}
    with tempfile.TemporaryDirectory(prefix="cc8d-v16-") as tmp:
        folder = Path(tmp)
        workspace = folder / "private"
        workspace.mkdir()
        for title, rows in [
            ("historical", historical),
            ("8D", [{"text": t} for g in cases.values() for t in g]),
        ]:
            summary = Counter()
            for row in rows:
                plan = adapter.route(row["text"], workspace)
                if title == "historical":
                    r = refs[row["lang"], row["id"]]
                    assert (len(plan["start"]) > 1 or bool(plan["after"])) == r[
                        "planned_team"
                    ]
                    assert plan["write"] == r["writable"]
                kind = project(cli, plan, folder)
                summary[kind] += 1
                summary["workers_" + str(len(plan["start"]))] += 1
                summary["separate_late_steps"] += len(plan["after"])
                summary["tested"] += 1
            assert summary["tested"] == (200 if title == "historical" else 24)
            output[title] = dict(summary)
        profile = {"model": "demo", "effort": "medium"}
        assert (
            project(cli, {"start": [profile, dict(profile, effort="high")]}, folder)
            == "mixed effort"
        )
        for n in (0, 4):
            try:
                project(cli, {"start": [profile] * n}, folder)
            except ValueError:
                continue
            raise AssertionError("invalid roster accepted")
    return output


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    opt = argparse.ArgumentParser(description=__doc__)
    opt.add_argument("--installed", action="store_true")
    args = opt.parse_args()
    root = (RUNTIME / "app" if args.installed else HERE / "vendor").resolve(strict=True)
    if args.installed and not root.is_relative_to(RUNTIME.resolve()):
        raise RuntimeError("Expected private install")
    verify(root)
    sys.path[:0] = [str(root), str(BASE)]
    ag = importlib.import_module("agensh")
    cli = importlib.import_module("agensh.cli")
    assert cli.paths.ROOT.resolve() == root and ag.__version__ == META["version"]
    assert (
        cli.harness_module()
        .load_config(
            overrides={"harness": "codex"},
            environ={"LLM_MODEL": "fixture", "REASONING_EFFORT": "medium"},
        )
        .model
        == "fixture"
    )
    output = test(cli)
    print(
        json.dumps(
            {
                "tag": META["tag"],
                "commit": PIN,
                "checked_blobs": len(META["blobs"]),
                "source": "installed" if args.installed else "offline subset",
                "results": output,
                "mode": "configuration only",
                "teams_started": 0,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    os.umask(0o077)
    main()
