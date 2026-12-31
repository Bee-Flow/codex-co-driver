"""Validate the installed 1.6 configuration pipeline. No dispatch entry point."""

import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import check16 as check

APP = (check.RUNTIME / "app").resolve(strict=True)
assert __debug__ and APP.is_relative_to(check.RUNTIME.resolve())
check.verify(APP)
sys.path[:0] = [str(APP), str(check.BASE)]
import adapter
from agensh import cli
from agensh.team import Team
from cases import cases

assert cli.paths.ROOT.resolve() == APP
codex = cli.load_module("cc8d_codex", APP / "core/agent/codex/config.py")
harness = cli.harness_module()


def layout(plan):
    members = plan["start"]
    if (
        not 1 <= len(members) <= 3
        or members[0]["role"] != "lead"
        or any(m["role"] == "lead" for m in members[1:])
    ):
        raise ValueError("invalid lead or size")
    if any(
        not m["role"] or not m["model"] or m["effort"] not in harness.EFFORTS
        for m in members
    ):
        raise ValueError("invalid profile")
    slots = cli.slot_names("cc8d", len(members))
    assert slots == [f"cc8d-worker{i + 1}" for i in range(len(members))]
    return [dict(slot=s, **m) for s, m in zip(slots, members, strict=True)]


def project(plan, folder):
    requested = layout(plan)
    result = {
        "start": requested,
        "after": plan["after"],
        "proposed_write": plan["write"],
        "route": "8A",
        "dispatch": False,
        "effective": None,
    }
    captured = []

    def capture(pack, *a, **kw):
        parsed = original(pack, *a, **kw)
        captured.append(parsed)
        return parsed

    original = cli.pack_setup
    with patch.object(cli, "pack_setup", capture):
        kind = check.project(cli, plan, folder)
    result["kind"] = kind
    if kind == "mixed effort":
        assert not captured
        result["reason"] = "mixed_effort_unsupported"
        return result
    (pack,) = captured
    setup = pack.config.setup_env("cc8d-probe")
    assert setup["AGENT_HARNESS_TOOLS"] == "all"
    models = pack.setup.get("agent_models") or {}
    result["agent_models"] = models
    spec = {
        "org": "cc8d",
        "repository": "synthetic",
        "channel": "task",
        "agent_models": models,
    }
    slots = [r["slot"] for r in requested]
    run = NS(
        slots=slots,
        spec=spec,
        name="probe",
        **{
            k: folder / k
            for k in (
                "agents",
                "work",
                "acp",
                "trajectories",
                "identities",
                "clock_file",
                "request_file",
                "skills",
                "tmp",
            )
        },
    )
    # Real Team method, with inert paths and addresses. No daemon or repository.
    endpoint = NS(url="http://localhost.invalid")
    team = NS(
        run=run,
        environment=dict(
            setup,
            AGENT_HARNESS="codex",
            AGENT_DISABLE_WEB_SEARCH="true",
            LLM_MODEL=requested[0]["model"],
            REASONING_EFFORT=requested[0]["effort"],
        ),
        gitea=endpoint,
        chat=endpoint,
        board_url=endpoint.url,
        board_token="",
        size=lambda: len(slots),
        route=None,
        install=NS(node="", gitea_mcp="", mattermost_mcp=""),
    )
    effective = []
    for member in requested:
        env = Team.bridge_environment(team, member["slot"])
        env.update(HOME=str(folder), AGENT_CONFIG_DIR=str(folder / "cfg"))
        settings = harness.load_config(overrides={"harness": "codex"}, environ=env)
        with patch.dict(os.environ, env, clear=True):
            cfg = codex.overrides(settings)
            assert harness.own_tools() and cfg["web_search"] == "disabled"
            assert (
                cfg["sandbox_mode"] == "danger-full-access"
                and cfg["approval_policy"] == "never"
            )
            assert (cfg["model"], cfg["model_reasoning_effort"]) == (
                member["model"],
                member["effort"],
            )
            effective.append(
                {
                    "slot": env["AGENT_NAME"],
                    "model": cfg["model"],
                    "effort": cfg["model_reasoning_effort"],
                    "tools": env["AGENT_HARNESS_TOOLS"],
                    "sandbox": cfg["sandbox_mode"],
                }
            )
    assert [e["slot"] for e in effective] == slots
    result.update(
        effective=effective,
        reason="unverified_permissions" if len(slots) > 1 else "solo_no_team",
    )
    return result


def run():
    adapter.freeze()
    os.umask(0o077)
    out = Path(tempfile.mkdtemp(dir=ROOT, prefix="audit-"))
    print(out.name, flush=True)
    with tempfile.TemporaryDirectory(dir=out) as d:
        folder = Path(d)
        workspace = folder / "private"
        workspace.mkdir()
        rows = []
        for lang in ["nl", "en"]:
            for x in adapter.score.read(
                adapter.ROOT / "evaluation" / (lang + ".jsonl")
            ):
                rows.append(("historical", x["id"], x["text"], x["write"]))
        for k, variants in cases.items():
            for i, text in enumerate(variants):
                rows.append(("8D", k + str(i), text, k != "py"))
        totals = {}
        with (out / "plans.jsonl").open("x") as log:
            for cohort, task, text, allowed in rows:
                p = adapter.route(text, workspace)
                item = project(p, folder)
                assert item["after"] == p["after"] and [
                    x["role"] for x in item["start"]
                ] == [x["role"] for x in p["start"]]
                item.update(
                    cohort=cohort,
                    task=task,
                    allowed_write=allowed,
                    permissions_match=p["write"] == allowed,
                )
                if not item["permissions_match"]:
                    item["guard"] = "hold for scope validation"
                print(json.dumps(item), file=log)
                totals.setdefault(cohort, Counter()).update(
                    [item["kind"], item["reason"]]
                )
        assert len(rows) == 224
        for cohort, key in [("historical", "historical"), ("8D", "8D")]:
            for kind in ["uniform", "profiles", "mixed effort"]:
                assert totals[cohort][kind] == check_results[key].get(kind, 0)
        first = {"role": "lead", "model": "demo", "effort": "medium"}
        second = dict(first, role="analyst", effort="high")
        test = project(
            {
                "start": [first, second],
                "after": [dict(first, role="reviewer")],
                "write": False,
            },
            folder,
        )
        assert (
            test["effective"] is None
            and test["reason"] == "mixed_effort_unsupported"
            and not test["dispatch"]
        )
        for members in (
            [],
            [first, first],
            [second, first],
            [first] + [second] * 3,
            [dict(first, effort="bogus")],
        ):
            try:
                layout({"start": members})
            except ValueError:
                continue
            else:
                raise AssertionError("unsafe plan accepted")
        cfg = folder / "reduced.py"
        cfg.write_text(
            "from agensh.skill.skill_pack import config\nconfig.for_task('reduced-probe',harness_tools='reduced')\n"
        )
        reduced = cli.pack_setup(cfg, [], [], [], "reduced-probe").config.setup_env(
            "reduced-probe"
        )
        reduced.update(HOME=str(folder), AGENT_CONFIG_DIR=str(folder / "cfg"))
        with patch.dict(os.environ, reduced, clear=True):
            opts = codex.overrides(
                harness.load_config(overrides={"harness": "codex"}, environ=reduced)
            )
            assert (
                not harness.own_tools() and opts["sandbox_mode"] == "danger-full-access"
            )
        summary = {
            "totals": totals,
            "negative_tests": 7,
            "teams_started": 0,
            "model_calls": 0,
            "verified_model_results": None,
            "unit_cost": None,
        }
        (out / "summary.json").write_text(json.dumps(summary, indent=2))
        print(json.dumps(summary))


if __name__ == "__main__":
    check_results = json.loads((ROOT / "offline.json").read_text())["results"]
    with patch.object(
        cli, "cmd_start", side_effect=AssertionError("dispatch forbidden")
    ):
        run()
