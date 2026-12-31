#!/usr/bin/python3 -I
"""Local T3 engineering router. All commands are on demand."""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge
import capacity
import discovery
import dispatch
import history
import registry
import routing
import telemetry
import verification


def parser():
    cli = argparse.ArgumentParser(
        prog="t3-router", description=__doc__, allow_abbrev=False
    )
    cli.add_argument("--json", action="store_true", help="Return structured output.")
    subs = cli.add_subparsers(dest="command", required=True)

    def sub(name, help_text, project=False):
        p = subs.add_parser(
            name, help=help_text, description=help_text, allow_abbrev=False
        )
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if project:
            p.add_argument(
                "--project",
                type=Path,
                default=Path.cwd(),
                help="Project or package directory (defaults to cwd).",
            )
        return p

    gui = sub("gui", "Inspect, install or restore just the optional desktop composer.")
    gui.add_argument(
        "operation",
        choices=("status", "install", "restore", "verify"),
        nargs="?",
        default="status",
    )
    gui.add_argument("--check", action="store_true", help="Preflight without changes.")
    hooks = sub(
        "hooks",
        "Open the actual T3 Codex profile for interactive hook review. No automatic trust changes.",
        True,
    )
    hooks.add_argument(
        "--window",
        action="store_true",
        help="Open a separate Konsole window on the current desktop.",
    )
    sub(
        "status",
        "Show resources, T3 workload, usage and the latest router decisions.",
        True,
    )
    sub(
        "cpu", "Take one local foreground CPU sample without reading command lines."
    ).add_argument(
        "--seconds",
        type=float,
        default=1.0,
        help="Sample for 0.25 to 10 seconds (default 1).",
    )
    sub(
        "doctor",
        "Check launch configuration, local catalog, hook trust, storage and dependencies.",
        True,
    )
    sub(
        "agents",
        "Show active T3 turns and the router job queue, excluding titles and prompts.",
    )
    sub(
        "stats",
        "Compare results by category, language, observed model and reasoning level.",
    )
    sub("roles", "Show available specialist profiles.")
    sub("maintain", "Apply the local 90-day / 10,000-job retention policy.")
    sub(
        "models", "List signed-in models, T3 visibility and supported options."
    ).add_argument("--refresh", action="store_true")
    tools = sub("tools", "Show tool availability in this project or package.", True)
    tools.add_argument(
        "filter", nargs="?", help="Case-insensitive tool name, language or category."
    )
    tools.add_argument(
        "--refresh",
        action="store_true",
        help="Refresh versions of trusted local programs.",
    )
    tools.add_argument("--details", action="store_true")
    sub("mode", "Show or set the local default routing strategy.").add_argument(
        "strategy", nargs="?", choices=routing.MODES
    )
    for name, description in (
        ("explain", "Explain a route without starting work."),
        (
            "dry-run",
            "Preview the route and selected tools without sending the task to T3.",
        ),
        (
            "advise",
            "Produce a short brief for the active lead. Use only a non-sensitive task summary.",
        ),
        ("start", "Start a new routed T3 chat and return immediately."),
        ("run", "Start a routed T3 chat and supervise its structured completion."),
    ):
        p = sub(name, description, True)
        p.add_argument("task", help="Task in Dutch or English, or - for stdin.")
        if name != "advise":
            p.add_argument("--mode", choices=routing.MODES)
            p.add_argument("--model", help="Exact selectable id from models.")
            p.add_argument("--effort", help="An effort advertised for that model.")
            p.add_argument("--role", choices=sorted(routing.PROFILES))
            p.add_argument(
                "--parallel",
                type=int,
                choices=(1, 2, 3, 4),
                help="Maximum simultaneous task lanes, subject to resource and safety limits.",
            )
        if name in ("run", "start"):
            p.add_argument(
                "--allow-edits",
                action="store_true",
                help="Confirm edits for this task within its scope and current sandbox. Read-only restrictions still apply.",
            )
            p.add_argument(
                "--local",
                action="store_true",
                help="Use the registered project folder instead of T3's workspace default.",
            )
            recovery = p.add_mutually_exclusive_group()
            recovery.add_argument(
                "--escalate",
                action="store_true",
                help="Allow a model or effort change on recovery, including after a manual selection.",
            )
            recovery.add_argument(
                "--no-escalate",
                action="store_true",
                help="Leave any corrections to the user.",
            )
    sub("queue", "Show active managed local checks without project or command names.")
    impact = sub(
        "impact",
        "Suggest affected tests without running project scripts. Keep mandatory suites.",
        True,
    )
    impact.add_argument(
        "paths", nargs="+", help="Changed paths relative to this project"
    )
    check = sub(
        "check",
        "Run an approved check with the local CPU scheduler. Use --final for mandatory gates.",
        True,
    )
    check.add_argument(
        "--scope",
        choices=("all", "server", "agent-hub", "mobile", "desktop"),
        default="all",
    )
    check.add_argument(
        "--input",
        action="append",
        default=[],
        help="Relevant input file, repeat for the complete input set.",
    )
    check.add_argument(
        "--reuse",
        action="store_true",
        help="Allow brief reuse of successful development checks with identical inputs.",
    )
    check.add_argument(
        "--final",
        action="store_true",
        help="Require fresh mandatory verification, even if a cached pass exists.",
    )
    check.add_argument(
        "--offline",
        action="store_true",
        help="Request local network isolation for a non-Bee Flow check.",
    )
    check.add_argument(
        "--timeout",
        type=float,
        default=3600,
        help="Foreground execution deadline in seconds (0, 86400].",
    )
    check.add_argument("--job", help="Attach numeric evidence to a running router job.")
    check.add_argument("argv", nargs=argparse.REMAINDER, help="-- COMMAND [ARG ...]")
    stage = sub(
        "refactor",
        "Capture a baseline, freeze contracts, verify them or compare the current map.",
        True,
    )
    stage.add_argument("job")
    stage.add_argument("step", choices=("baseline", "freeze", "verify", "compare"))
    stage.add_argument(
        "--contract",
        action="append",
        default=[],
        help="Tracked path relative to the repository root.",
    )
    sub(
        "map",
        "Read the Git index and propose boundaries and compatibility checks.",
        True,
    )
    benchmark = sub(
        "benchmark",
        "Run the offline bilingual routing and scripted execution benchmark.",
    )
    benchmark.add_argument("--write", action="store_true")
    variant = benchmark.add_mutually_exclusive_group()
    variant.add_argument(
        "--scope",
        action="store_true",
        help="Exercise scope, opt-outs, feedback and explicit requests on the bilingual regression sets.",
    )
    variant.add_argument(
        "--teams",
        action="store_true",
        help="Exercise scope and optional delegation on all three synthetic regression sets.",
    )
    variant.add_argument(
        "--gpu",
        action="store_true",
        help="Evaluate the installed local Qwen3 embedding model with synthetic data on Vulkan.",
    )
    sub(
        "rollback", "Restore pre-upgrade files, checking for later changes first."
    ).add_argument("--check", action="store_true")
    for name, description in (
        (
            "show",
            "Inspect a job, its evidence and individual attempts without private identifiers.",
        ),
        (
            "checkpoint",
            "Record a phase and optional issue. Keep the actual handoff inside the T3 thread.",
        ),
        ("finish", "Report observed checks for an existing active-thread job."),
        (
            "feedback",
            "Record the user's evaluation. Only explicit ratings affect adaptive model routing.",
        ),
        (
            "resume",
            "Continue a confirmed interrupted or failed supervised job after checks.",
        ),
        (
            "release",
            "Release a stale or uncertain local claim after confirming the run stopped in T3.",
        ),
    ):
        p = sub(name, description, name == "resume")
        p.add_argument("job")
        if name == "resume":
            p.add_argument(
                "--allow-edits",
                action="store_true",
                help="Confirm the unfinished edit scope for this recovery attempt.",
            )
            p.add_argument(
                "--thread",
                help="Original T3 thread id if the launcher title was changed.",
            )
        if name == "checkpoint":
            p.add_argument("--phase", choices=history.PHASES, required=True)
            p.add_argument("--issue", choices=history.ISSUES)
        if name in ("finish", "feedback"):
            p.add_argument("--tests", choices=history.EVIDENCE)
            p.add_argument("--review", choices=history.EVIDENCE)
            p.add_argument("--tool", action="append", default=[])
        if name == "feedback":
            p.add_argument("--quality", choices=history.OUTCOMES, required=True)
            p.add_argument("--corrected", action="store_true")
        if name == "release":
            p.add_argument("--confirmed-stopped", action="store_true", required=True)
    return cli


def dump(data):
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


def table(rows, fields):
    names = fields.split()
    cells = [names] + [
        [str(r.get(k)) if r.get(k) is not None else "—" for k in names] for r in rows
    ]
    widths = [max(map(len, col)) for col in zip(*cells)]
    for row in cells:
        print(
            "  ".join(value.ljust(width) for value, width in zip(row, widths)).rstrip()
        )
    if not rows:
        print("No matching records.")


def task_input(arg):
    text = sys.stdin.read() if arg == "-" else arg
    if not text.strip():
        raise ValueError("An engineering task is required.")
    return text


def project(args):
    path = args.project.expanduser().resolve()
    if not path.is_dir():
        raise ValueError("The project directory does not exist.")
    return path


def model_list(catalog):
    result = []
    for name, row in catalog["models"].items():
        result.append(
            {
                "id": name,
                "t3": "hidden" if row["hidden"] else row["t3"],
                "efforts": "/".join(row["efforts"]),
                "extra_speeds": "/".join(row["speeds"]) or None,
                "default": row["default_effort"],
                "multi_agent": row.get("multi_agent"),
            }
        )
    table(result, "id t3 efforts extra_speeds default")
    print(
        "T3 default",
        catalog["default"],
        catalog["default_options"],
        "runtime",
        catalog["runtime"],
    )
    print("Codex collaboration modes", catalog.get("collaboration_modes", []))
    print("Launcher uses Standard. Extra speeds remain opt-in in T3.")
    if catalog["t3_only"]:
        print(
            "T3 records without signed-in confirmation (excluded):",
            ", ".join(catalog["t3_only"]),
        )


def overview(args):
    catalog = discovery.catalog()
    current = None
    warning = None
    with history.database() as db:
        try:
            telemetry.sync(db, catalog)
            current = telemetry.active(catalog)
        except (sqlite3.Error, OSError, ValueError, TypeError):
            warning = "T3 measurements unavailable. Check doctor after a T3 update."
        if args.command == "stats":
            return {
                "groups": history.stats(db),
                "native_agents": history.team_summary(db),
                "route_plans": history.routing_summary(db),
                "verification": verification.summary(db),
                "warning": warning,
                "token_scope": "main_agent",
                "measured_savings": None,
                "estimated_savings": None,
            }
        checks = verification.check_summary(db)
        mode = history.setting(db, "mode")
        recent = [
            dict(row)
            for row in db.execute("""SELECT id,origin,category,role,selected,effort,
            actual,actual_effort,status,phase,tests,review,quality,confidence,slots,retries,choice_reason,
            escalations,duration_est AS minutes_est,elapsed AS seconds_measured,input,cached,output,
            context_percent,tools,issue FROM jobs ORDER BY updated DESC LIMIT 10""")
        ]
        jobs = [
            dict(row)
            for row in db.execute("""SELECT id,category,role,selected,effort,actual,
            actual_effort,status,phase,slots,retries,issue FROM jobs
            WHERE status IN ('starting','running','verifying','recovering','uncertain','stale')
            ORDER BY updated DESC LIMIT 50""")
        ]
    result = {
        "mode": mode,
        "t3_active": current,
        "jobs": jobs,
        "warning": warning,
        "local_checks": checks,
    }
    if args.command == "status":
        result.update(
            host=capacity.resources(project(args)),
            monitor=capacity.monitor(),
            limits=discovery.quota(),
            recent=recent,
            token_scope="main_agent",
            measured_savings=None,
            estimated_savings=None,
        )
    return result


def display_overview(data):
    if data["warning"]:
        print(data["warning"])
    if "groups" in data:
        table(
            data["groups"],
            "category language model effort observed jobs rated passed first_pass retries escalations input cached output",
        )
        print(
            "Input includes cached input. Only explicit ratings establish acceptance."
        )
        print("Main-agent tokens only. Comparable subscription savings are unknown.")
        if data.get("native_agents"):
            totals = data["native_agents"]
            print(
                f"Native agents in {totals['measured_turns']} measured turns · {totals['agents']} observed · "
                f"{totals['completed']} completed · {totals['failed']} failed"
            )
            print(
                f"Team requests with a registered agent · {totals['requests_with_agents']}/{totals['team_requests']}"
            )
        if data.get("verification"):
            proof = data["verification"]
            print(
                f"Turn evidence · {proof['checked']} checked · {proof['unchanged']} unchanged · "
                f"{proof['unverified']} unverified · {proof['pending']} without a receipt · "
                f"{proof['missing_review']} missing independent review"
            )
        return
    print("T3 engineering  • ", data["mode"].upper())
    if "host" in data:
        host = data["host"]
        disk = host["disk"]
        print(
            f"Host  {host['logical_cpus']} logical CPUs, load {host['load']}, "
            f"{host['memory_gib']['MemAvailable']} GiB available, GPU {host['gpu_busy_percent']}%"
        )
        print(
            f"Disk  {disk['status']}, {disk['free_GiB']} GiB free, "
            f"metadata {disk.get('metadata_pct', '?')}%, estimated headroom {disk.get('metadata_headroom_est_GiB', '?')} GiB"
        )
        print(
            "T3 Desk",
            data["monitor"].get("activity"),
            "   Bee Flow checks",
            data["monitor"]["bee_flow_queue"],
        )
        for window in data["limits"]:
            print(
                "Subscription",
                window["remaining_percent"],
                "% remaining in",
                window["minutes"],
                "minute window",
            )
        if not data["limits"]:
            print("No fresh subscription measurement.")
    if data["t3_active"] is not None:
        print("Active T3 Codex turns")
        table(
            data["t3_active"],
            "thread kind requested requested_effort actual duration_s context_percent",
        )
    print("Local jobs awaiting completion or inspection")
    table(
        data["jobs"],
        "id role selected effort actual actual_effort status phase retries",
    )
    if "recent" in data:
        checks = data.get("local_checks", {})
        if checks.get("checks"):
            print(
                "Local checks",
                checks["checks"],
                "reused",
                checks["reused"],
                "prior time avoided (estimate, seconds)",
                checks.get("estimated_seconds_avoided"),
            )
        print("Recent decisions")
        table(
            data["recent"],
            "id category role selected effort status tests review seconds_measured",
        )
        print(
            "Use t3-router stats for verified history. Subscription savings are unknown."
        )


def show_route(plan):
    print(
        f"{plan['model']}  {plan['effort']}  Standard  •  {plan['mode'].upper()}  •  {plan['role']}"
    )
    print(plan["profile"])
    if plan.get("primary_goal"):
        print("Goal", plan["primary_goal"], "•", " → ".join(plan["stages"]))
        print("Specialists", ", ".join(plan["specialists"]))
        if plan["secondary_goals"]:
            print("Supporting goals", ", ".join(plan["secondary_goals"]))
    print(
        f"{plan['category']}, {plan['language']}, {plan['project']}, {plan['risk']} risk, "
        f"complexity {plan['complexity']}/5, heuristic confidence {plan['confidence']:.2f}"
    )
    print(
        "Read-only" if plan["read_only"] else "Scoped work",
        "•",
        plan["scope"],
        "scope",
        "•",
        plan["parallelism"],
        "lane(s) maximum",
        "•",
        plan["context"],
        "context • estimate",
        plan["estimated_minutes"],
        "minutes",
    )
    print(
        "Tests",
        plan["test_evidence"],
        "• independent review",
        plan["independent_review"],
        "• refactor playbook",
        plan["refactor"],
    )
    team = plan["team"]
    print("Team plan" if team["steps"] else "Solo", "•", team["reason"])
    for step in team["steps"]:
        phase = "In parallel" if step["phase"] == "start" else "After edits"
        if plan["scope"] == "unspecified" and step["native"] == "scout":
            phase = "Before edits"
        print(
            f"  {phase} · {step['native']} · {step['model']} {step['effort']} · {step['purpose']}"
        )
    if plan["tools"]:
        print("Tools", ", ".join(plan["tools"]))
    print(
        "Signals",
        ", ".join(plan["signals"]) or "no direct match",
        "• semantic",
        plan["semantic"],
        plan["semantic_score"],
    )
    for reason in plan["reasons"]:
        print(" -", reason)


def execute_task(args):
    cwd = project(args)
    text = task_input(args.task)
    if args.command == "advise":
        answer = bridge.advise_active(text, cwd)
        dump({"brief": answer}) if args.json else print(answer)
        return 0
    options = {
        k: getattr(args, k) for k in ("mode", "model", "effort", "role", "parallel")
    }
    with history.database() as db:
        plan = bridge.compute(text, cwd, db, **options)
    if args.command in ("dry-run", "explain"):
        dump(plan) if args.json else show_route(plan)
        return 0
    if not plan["read_only"] and not args.allow_edits:
        raise ValueError(
            "This route proposes edits. Review with dry-run and pass --allow-edits only for an authorized change."
        )
    auto = getattr(args, "escalate", False) or not (
        getattr(args, "no_escalate", False) or args.model or args.effort
    )
    response = dispatch.dispatch(
        cwd,
        text,
        plan,
        args.command == "run",
        local=args.local,
        auto_escalate=auto,
        manual_role=bool(args.role),
        allow_edits=args.allow_edits,
    )
    dump(response)
    return 0 if response.get("signal", "done") == "done" else 2


def report_job(args):
    with history.database() as db:
        if args.command in ("show", "release", "feedback"):
            try:
                telemetry.sync(db, discovery.catalog(offline=True))
            except (OSError, sqlite3.Error):
                if args.command == "release":
                    raise
        job = history.get(db, args.job)
        if args.command == "show":
            hidden = {
                "session",
                "turn",
                "thread",
                "workspace",
                "lease",
                "candidate_set",
            }
            record = {k: v for k, v in job.items() if k not in hidden}
            record["attempts"] = [
                {k: v for k, v in a.items() if k not in ("run", "job")}
                for a in history.attempts(db, args.job)
            ]
            if job["origin"] == "launcher":
                import resume8f

                record["recovery"] = resume8f.report(db, args.job)
            record["token_scope"] = "main_agent"
            record["local_checks"] = verification.check_summary(db, args.job)
            record["verification"] = verification.report(db, args.job)
            record["tools"] = json.loads(record["tools"] or "[]")
            dump(record)
            return
        if args.command == "checkpoint":
            if job["status"] not in history.ACTIVE:
                raise ValueError("Checkpoints require an active job.")
            history.update(db, args.job, phase=args.phase, issue=args.issue)
        elif args.command == "release":
            if job["status"] not in ("uncertain", "stale"):
                raise ValueError(
                    "Only stale or uncertain jobs may be released explicitly."
                )
            if job["thread"] and any(
                j["thread"] == job["thread"][:10]
                for j in telemetry.active(discovery.catalog(offline=True))
            ):
                raise ValueError("This job is running in T3.")
            history.update(db, args.job, status="released")
        else:
            if set(args.tool) - {t["name"] for t in registry.CATALOG}:
                raise ValueError("Use exact registry tool names only.")
            if args.command == "finish" and job["measured"]:
                attempts = history.attempts(db, args.job)
                if job["status"] in (
                    "failed",
                    "cancelled",
                    "interrupted",
                    "blocked",
                    "released",
                ) or (
                    attempts
                    and (attempts[-1]["signal"] or attempts[-1]["state"] != "completed")
                ):
                    raise ValueError(
                        "A terminal execution outcome cannot be replaced with a manual report."
                    )
            tests = args.tests or job["tests"]
            review = args.review or job["review"]
            tools = sorted(set(json.loads(job["tools"] or "[]") + args.tool))
            if (
                args.command == "finish"
                and "fail" not in (tests, review)
                and not verification.compare_refactor(db, args.job, Path.cwd())
            ):
                raise ValueError(
                    "Unresolved verification or contract evidence. Recheck before reporting completion."
                )
            issue = verification.assessment(db, job, tests, review)
            fields = {"tests": tests, "review": review, "tools": json.dumps(tools)}
            if args.command == "feedback":
                if args.quality == "accepted" and (
                    issue
                    or job["status"]
                    in ("failed", "cancelled", "interrupted", "blocked", "released")
                ):
                    raise ValueError(
                        "Missing or failed verification. Record the required evidence before acceptance."
                    )
                fields.update(verification.rating_fields(args.quality, args.corrected))
            elif args.command == "finish":
                if args.tests is None and args.review is None and not args.tool:
                    raise ValueError("Report a test, a review or a tool actually used.")
                if job["feedback"]:
                    raise ValueError("An explicit rating already exists for this job.")
                if issue in ("regression", "contracts", "finding") and "fail" not in (
                    tests,
                    review,
                ):
                    raise ValueError(
                        "Unresolved verification. A reported pass cannot clear a measured failure."
                    )
                if job["origin"] != "launcher" or job["measured"]:
                    failed = "fail" in (tests, review)
                    complete = not issue and tests in ("pass", "na")
                    fields.update(
                        phase="delivery" if complete and not failed else "verification",
                        status="failed"
                        if failed
                        else ("completed" if job["measured"] else "ended")
                        if complete
                        else "unverified",
                    )
            history.update(db, args.job, **fields)
        updated = history.get(db, args.job)
        dump(
            {
                key: updated[key]
                for key in (
                    "id",
                    "phase",
                    "status",
                    "tests",
                    "review",
                    "quality",
                    "issue",
                )
            }
        )


def doctor(cwd):
    import shutil

    import install
    from semantic import classify

    health = {}
    for binary in ("codex", "t3", "t3-desk", "bf-check", "bf-queue", "t3-check", "git"):
        health[binary] = bool(shutil.which(binary))
    health["router_installation"] = install.inspect()
    desktop_compatible = False
    if (discovery.HERE / "gui/release.json").is_file():
        from gui import compat

        desktop = compat.check()
        desktop_compatible = desktop["tests_passed"]
        health["desktop_composer"] = desktop["state"]
        health["desktop_compatibility"] = desktop
    try:
        dispatch.provider_check()
        health["chatgpt"] = True
    except (RuntimeError, OSError, subprocess.SubprocessError):
        health["chatgpt"] = False
    try:
        with discovery.app() as request:
            config = request("config/read", {"includeLayers": False})["config"]
            health["routing_loaded"] = "t3-router advise" in (
                config.get("developer_instructions") or ""
            )
            health["native_roles"] = sorted(
                k
                for k in config.get("agents", {})
                if (discovery.LAUNCHER.parent / "roles" / (k + ".toml")).exists()
            )
            health["enforced_provider"] = (
                config.get("model_provider") == "openai"
                and config.get("forced_login_method") == "chatgpt"
            )
        health["hooks"] = discovery.hook_status()
    except (
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ):
        health["routing_loaded"] = False
        health["hooks"] = {}
    health["hook_review_needed"] = [
        k
        for k in ("userPromptSubmit", "stop", "subagentStop")
        if health["hooks"].get(k) != "trusted"
    ]
    try:
        # Diagnostics should still work with a read-only home, stale or absent catalogue.
        cat = discovery.catalog(offline=True)
        if not cat["models"] or time.time() - cat["fetched"] > 21600:
            try:
                cat = discovery.catalog()
            except (
                OSError,
                ValueError,
                TypeError,
                RuntimeError,
                subprocess.SubprocessError,
            ):
                health["catalog_refresh"] = "unavailable"
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        cat = {"models": {}, "fetched": 0}
    health["selectable_models"] = list(routing.candidates(cat))
    fetched = cat["fetched"]
    health["catalog_age_seconds"] = (
        int(time.time() - fetched) if isinstance(fetched, (int, float)) else None
    )
    health["semantic"] = classify("Locate the source file for the command")[0]
    health["registry_entries"] = len(registry.CATALOG)
    host = capacity.resources(cwd)
    health["disk"] = host["disk"]
    from contextlib import closing

    import scheduler5

    try:
        with closing(
            sqlite3.connect(
                (discovery.STATE / "history.sqlite").as_uri() + "?mode=ro",
                uri=True,
                timeout=0.25,
            )
        ) as db:
            health["history"] = db.execute("PRAGMA quick_check").fetchone()[0]
            health["history_version"] = db.execute("PRAGMA user_version").fetchone()[0]
    except (OSError, sqlite3.Error):
        health.update(history="unavailable", history_version=None)
    try:
        health["queue"] = scheduler5.summary()
    except (ValueError, OSError, KeyError):
        health["queue"] = {"status": "unavailable"}
    try:
        telemetry.active(cat)
        health["t3_projections"] = True
    except (OSError, sqlite3.Error, ValueError, TypeError):
        health["t3_projections"] = False
    health["operational"] = bool(
        all(
            health.get(k)
            for k in (
                "codex",
                "t3",
                "chatgpt",
                "enforced_provider",
                "routing_loaded",
                "selectable_models",
            )
        )
        and health["history"] == "ok"
        and health["router_installation"] == "installed"
        and health["t3_projections"]
        and health["catalog_age_seconds"] is not None
        and health["catalog_age_seconds"] < 86400
    )
    if health["hook_review_needed"]:
        health["hook_note"] = (
            "Run t3-router hooks in a trusted project, then review /hooks. Active chats can use the routing instructions and manual checks."
        )
    health["desktop_operational"] = bool(
        health["operational"]
        and not health["hook_review_needed"]
        and desktop_compatible
    )
    return health


def gpu_benchmark():
    """Run the separate optional teacher only on an explicit benchmark request."""
    import fcntl

    directory = discovery.HERE / "semantic"
    with (discovery.HERE.parent / "heavy.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "The shared heavy-check slot is busy. Retry when idle."
            ) from None
        if (
            len(os.sched_getaffinity(0)) < 2
            or capacity.memory()["MemAvailable"] < 8
            or (capacity.gpu() or 0) > 85
            or (capacity.pressure("memory") or 0) > 5
        ):
            raise RuntimeError(
                "GPU evaluation deferred under current CPU, GPU or memory pressure."
            )
        result = subprocess.run(
            [directory / ".venv/bin/python", "-I", directory / "project_gpu.py"],
            cwd=directory,
            env={
                "HOME": str(discovery.HOME),
                "LANG": "C.UTF-8",
                "PATH": "/usr/bin:/bin",
                "OPENBLAS_NUM_THREADS": "1",
                "HF_HUB_OFFLINE": "1",
            },
            capture_output=True,
            check=False,
            text=True,
            timeout=140,
        )
        if result.returncode:
            raise RuntimeError(
                "Offline GPU evaluation unavailable. Verify the local Qwen3 0.6B file, Vulkan0, Bubblewrap and the isolated Python environment."
            )
        return json.loads(result.stdout)


def main():
    os.umask(0o077)
    args = parser().parse_args()
    action = args.command
    if action == "hooks":
        dispatch.provider_check()
        root = project(args)
        env = discovery.provider_env()
        for key in ("CODEX_THREAD_ID", "T3CODE_THREAD_ID"):
            env.pop(key, None)
        launch = str(discovery.LAUNCHER)
        if args.window:
            if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
                raise RuntimeError(
                    "No desktop detected. Run t3-router hooks in a terminal."
                )
            child = subprocess.Popen(
                [
                    "/usr/bin/konsole",
                    "--separate",
                    "--workdir",
                    str(root),
                    "-p",
                    "LocalTabTitleFormat=T3 Code - Hook review",
                    "-e",
                    launch,
                ],
                env=env,
                cwd=root,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                print(
                    "Konsole started. Choose Review hooks or /hooks. Review UserPromptSubmit and Stop individually."
                )
                return 0
            raise RuntimeError("Konsole could not start a dedicated terminal.")
        if not sys.stdin.isatty():
            raise RuntimeError("Run t3-router hooks in an interactive terminal.")
        os.chdir(root)
        os.execve(launch, [launch], env)
    if action in ("dry-run", "explain", "start", "run", "advise"):
        return execute_task(args)
    if action == "cpu":
        snapshot = capacity.cpu_sample(args.seconds)
        if args.json:
            dump(snapshot)
        else:
            print(
                f"{snapshot['sample_seconds']}s sample, {snapshot['logical_cpus']} logical CPUs, host busy {snapshot['host_busy_pct']}%"
            )
            table(snapshot["top"], "pid process one_cpu_pct host_pct")
            print(
                "100% of one logical CPU is one busy hardware thread. No command lines or history collected."
            )
        return 0
    if action in ("status", "agents", "stats"):
        data = overview(args)
        dump(data) if args.json else display_overview(data)
    elif action == "models":
        cat = discovery.catalog(refresh=args.refresh)
        dump(cat) if args.json else model_list(cat)
    elif action == "tools":
        rows = registry.inventory(project(args), refresh=args.refresh)
        if args.filter:
            query = args.filter.casefold()
            tag = any(query in r["languages"] or query in r["categories"] for r in rows)
            rows = [
                r
                for r in rows
                if (not tag and query in r["name"].casefold())
                or query in r["languages"]
                or query in r["categories"]
            ]
        if args.json:
            dump(rows)
        elif args.details or (args.filter and len(rows) <= 6):
            for r in rows:
                print(f"{r['name']}  {r['status']}  {r['version']}  {r['resources']}")
                print("  ", r["invocation"])
                print("  ", r["constraints"], r["verification"])
        else:
            table(rows, "name status version resources")
            print(
                sum(r["available"] for r in rows),
                "available of",
                len(rows),
                "entries in this scope",
            )
    elif action == "doctor":
        health = doctor(project(args))
        dump(health)
        return 0 if health["operational"] else 1
    elif action == "mode":
        with history.database() as db:
            if args.strategy:
                history.set_value(db, "mode", args.strategy)
            value = history.setting(db, "mode")
        dump({"mode": value}) if args.json else print(value)
    elif action == "roles":
        if args.json:
            dump(routing.PROFILES)
        else:
            for role, profile in routing.PROFILES.items():
                print(f"{role:<14}", profile)
    elif action == "queue":
        import scheduler5

        try:
            dump(scheduler5.summary())
        except (ValueError, OSError, KeyError):
            dump({"status": "unavailable", "running": None, "waiting": None})
            return 1
    elif action == "impact":
        import impact5

        dump(impact5.analyze(project(args), args.paths))
    elif action == "check":
        import checks

        command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
        cwd = project(args)
        if args.job:
            with history.database() as db:
                if history.get(db, args.job)["status"] not in (
                    *history.ACTIVE,
                    "failed",
                    "unverified",
                ):
                    raise ValueError("Check evidence needs an active job.")
        result = checks.run(
            cwd,
            command,
            inputs=args.input,
            reuse=args.reuse,
            final=args.final,
            scope=args.scope,
            job=args.job,
            offline=args.offline,
            timeout=args.timeout,
        )
        if args.job:
            with history.database() as db:
                verification.record(
                    db, args.job, command, result, args.final, cwd, args.scope
                )
        dump(result)
        return result["exit_code"] if result["exit_code"] >= 0 else 1
    elif action == "refactor":
        import refactor

        with history.database() as db:
            job = history.get(db, args.job)
            if job["status"] not in (*history.ACTIVE, "failed", "unverified"):
                raise ValueError("Use an active job for refactor stages.")
            result = refactor.stage(
                db, args.job, project(args), args.step, args.contract
            )
            phase = {
                "baseline": "baseline",
                "freeze": "contracts",
                "verify": "verification",
                "compare": "integration",
            }[args.step]
            history.update(
                db, args.job, phase=phase, issue=None if result["ok"] else "contracts"
            )
        dump(result)
        return 0 if result["ok"] else 1
    elif action == "map":
        import refactor

        result = refactor.plan(project(args))
        dump(result)
        return 1 if result.get("status") == "unavailable" else 0
    elif action == "benchmark":
        if args.scope:
            import scope_eval

            report = scope_eval.regression()
            report["sealed"] = scope_eval.sealed_summary(report)
            if args.write:
                discovery.save(discovery.STATE / "scope-benchmark.json", report)
            if args.json:
                dump(report)
            else:
                print(report["scope"])
                sealed = report["sealed"]
                if sealed:
                    suffix = "same policy" if sealed["matches"] else "earlier policy"
                    print(
                        f"Archived first pass on separate prompts · {sealed['before']}/{sealed['samples']} before · "
                        f"{sealed['after']}/{sealed['samples']} after · {suffix}"
                    )
                for name, result in report["suites"].items():
                    breakdown = " · ".join(
                        f"{key} {a}/{b}"
                        for key, (a, b) in result["by_dimension"].items()
                    )
                    print(
                        f"{name} · all {result['all_match']}/{result['samples']} · {breakdown} · median {result['median_ms']} ms"
                    )
            return 0
        if args.teams:
            import team_eval

            report = team_eval.regression()
            if args.write:
                discovery.save(discovery.STATE / "team-benchmark.json", report)
            if args.json:
                dump(report)
            else:
                print(report["scope"])
                for name, result in report["suites"].items():
                    print(
                        f"{name} · team choice {result['strategy_matches']}/{result['samples']} · "
                        f"scope {result['scope_matches']}/{result['scope_scored']} · "
                        f"extra teams {result['team_on_solo']} · missed teams {result['solo_on_team']} · "
                        f"median {result['median_ms']} ms"
                    )
            return 0
        if args.gpu:
            report = gpu_benchmark()
            if args.write:
                discovery.save(discovery.HERE / "semantic/gpu-evaluation.json", report)
            dump(report)
            return 0
        import bench

        report = bench.run(discovery.catalog(offline=True))
        if args.write:
            discovery.save(discovery.HERE / "benchmark.json", report)
            (discovery.HERE / "benchmark.md").write_text(bench.markdown(report))
        dump(report) if args.json else print(bench.markdown(report))
    elif action == "maintain":
        with history.database() as db:
            history.maintain(db)
            dump(
                {
                    "jobs": db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
                    "retention_days": history.RETENTION_DAYS,
                }
            )
    elif action == "resume":
        outcome = dispatch.resume(
            args.job, project(args), args.thread, allow_edits=args.allow_edits
        )
        dump(outcome)
        return 0 if outcome.get("signal") == "done" else 2
    elif action in ("checkpoint", "show", "finish", "feedback", "release"):
        report_job(args)
    elif action == "gui":
        if args.operation == "verify":
            from gui import compat

            report = compat.check(full=True)
            dump(report)
            return 0 if report["tests_passed"] else 1
        from gui import deploy

        dump(deploy.manage(args.operation, args.check))
    elif action == "rollback":
        import install

        dump(install.rollback(check=args.check))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Stopped waiting. Check T3 before resuming or starting any other job.")
    except (RuntimeError, ValueError) as error:
        sys.exit("t3-router: " + str(error))
    except (
        OSError,
        sqlite3.Error,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        sys.exit(
            f"t3-router: {type(error).__name__}. Check t3-router doctor and inspect T3 before retrying."
        )
