"""Start real Codex threads through the supported T3 CLI. Reuse a thread for bounded corrections."""

import fcntl
import json
import os
import re
import sqlite3
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import bridge
import discovery
import history
import journey
import resume8f
import routeplan
import routing
import telemetry
import verification
from outcome import evidence

MAX_RETRIES = 2
ID_PATTERN = re.compile(r"[A-Za-z0-9._:-]{5,150}")
RUN_PATTERN = re.compile(r"(?:[A-Za-z0-9._:-]|%[0-9a-fA-F]{2}){5,220}")
SCHEMA = discovery.HERE / "result.schema.json"
HANDOFF = (
    "Keep a concise handoff in this T3 thread covering objective, relevant files, decisions, completed "
    "work, changes present, failed approaches, checks, remaining problems and acceptance criteria. "
    "Do not repeat successful work. Stop for unresolved approvals or an actual change in user scope."
)


def provider_check():
    for variable, expected in (
        ("T3CODE_HOME", discovery.T3.parent),
        ("CODEX_HOME", discovery.HOME / ".codex"),
    ):
        if (
            os.getenv(variable)
            and Path(os.environ[variable]).resolve() != expected.resolve()
        ):
            raise RuntimeError(
                "The current profile differs from this router installation."
            )
    if os.getenv("T3CODE_SERVER_URL"):
        raise RuntimeError("This router is configured for the local T3 environment.")
    raw = discovery.read(discovery.T3 / "settings.json", {})
    provider = raw.get("providerInstances", {}).get("codex", {})
    config = provider.get("config", {})
    if (
        not provider.get("enabled")
        or provider.get("driver") != "codex"
        or config.get("binaryPath") != str(discovery.LAUNCHER)
    ):
        raise RuntimeError(
            "The configured T3 Codex launcher has changed. Run t3-router doctor."
        )
    check = subprocess.run(
        [discovery.HOME / ".local/bin/codex", "login", "status"],
        env=discovery.provider_env(),
        capture_output=True,
        check=False,
        timeout=8,
    )
    if check.returncode or b"using ChatGPT" not in check.stdout + check.stderr:
        raise RuntimeError(
            "ChatGPT login is unavailable for the current Codex profile."
        )


def options(model, effort):
    return [
        "--provider",
        "codex",
        "--model",
        model,
        "--option",
        "reasoningEffort=" + effort,
        "--option",
        "serviceTier=default",
    ]


def start_command(project, plan, job, wait=False, local=False):
    args = [
        "t3",
        "thread",
        "start",
        str(project),
        "-",
        "--json",
        "--title",
        f"Router · {plan['role']} · {job}",
        *options(plan["model"], plan["effort"]),
    ]
    if local:
        args.append("--local")
    if wait:
        args.extend(["--wait", "--output-schema", str(SCHEMA)])
    return args


def run_cli(args, text=None):
    """Use stdin for prompts. Never echo diagnostics which might include task text or credentials."""
    command = [
        discovery.HOME / ".local/bin/t3",
        *args[1:],
        "--base-dir",
        discovery.T3.parent,
    ]
    proc = subprocess.run(
        command,
        check=False,
        input=text,
        capture_output=True,
        text=True,
        env=discovery.provider_env(),
        timeout=None if "--wait" in args else 45,
    )
    try:
        payload = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError(
            f"T3 {args[2]} returned no valid JSON (exit {proc.returncode}). Inspect T3 before retrying."
        ) from None
    if not isinstance(payload, dict) or not payload:
        raise RuntimeError("Unexpected T3 response. Check the original thread.")
    if proc.returncode != 0:
        if proc.returncode == 2 and "--wait" in args:
            return {
                "threadId": payload.get("threadId"),
                "runId": payload.get("runId"),
                "output": {"signal": "needs_input"},
            }
        raise RuntimeError(
            f"T3 {args[2]} stopped (exit {proc.returncode}). Check T3 before retrying."
        )
    if "--wait" in args and payload.get("status") != "completed":
        raise RuntimeError("The T3 run did not complete. Check the original thread.")
    return payload


def thread_id(payload):
    value = payload.get("threadId") or (payload.get("thread") or {}).get("threadId")
    if (
        not isinstance(value, str)
        or not ID_PATTERN.fullmatch(value)
        or value.startswith("-")
    ):
        raise RuntimeError("Missing or invalid T3 thread ID. Check T3 before retrying.")
    return value


def repository(root):
    git = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(root), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
        timeout=4,
    )
    scope = (
        Path(git.stdout.strip()).resolve() if git.returncode == 0 else root.resolve()
    )
    return scope


def target(cwd):
    """T3 may otherwise map a sibling worktree back to its main checkout."""
    cwd = cwd.resolve()
    with telemetry.projections() as db:
        rows = db.execute("""SELECT workspace_root, project_id,default_thread_env_mode
            FROM projection_projects WHERE deleted_at IS NULL AND archived_at IS NULL""").fetchall()
    possible = [
        (Path(r["workspace_root"]).resolve(), r) for r in rows if r["workspace_root"]
    ]
    matches = [(path, r) for path, r in possible if cwd.is_relative_to(path)]
    if not matches:
        raise RuntimeError(
            "Open this exact checkout as a local T3 project before starting a routed thread."
        )
    path, project = max(matches, key=lambda item: len(item[0].parts))
    if len([r for root, r in matches if root == path]) != 1 or repository(
        cwd
    ) != repository(path):
        raise RuntimeError(
            "Ambiguous workspace or nested repository. Open this checkout separately in T3."
        )
    return path, project["project_id"], project["default_thread_env_mode"]


@contextmanager
def lease(root, job=None, thread=None):
    """Serialize launches in a checkout, including asynchronous and interrupted runs."""
    scope = repository(root)
    key = history.digest(str(scope))
    name = "lease-" + key
    with (discovery.STATE / name).open("a") as stream:
        action = fcntl.LOCK_EX
        try:
            fcntl.flock(stream, action | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "A router job owns this worktree. Check t3-router status."
            ) from None
        with history.database() as db:
            telemetry.sync(db, discovery.catalog(offline=True))
            busy = db.execute(
                """SELECT id FROM jobs WHERE lease=? AND id!=? AND origin='launcher'
                AND status IN ('starting','running','verifying','recovering','uncertain','stale') LIMIT 1""",
                (key, job or ""),
            ).fetchone()
        if busy:
            raise RuntimeError(
                f"Existing job {busy[0]} needs inspection before another launch in this checkout."
            )
        if telemetry.active_in(scope, thread):
            raise RuntimeError(
                "T3 already has an active run in this workspace. Check t3-router agents."
            )
        yield key


def next_assignment(job, issue, catalog):
    """Recover only a known incomplete task. Never blindly replay a user prompt."""
    if issue not in (
        "failed",
        "regression",
        "complexity",
        "contracts",
        "inefficient",
        "finding",
        "interrupted",
    ):
        return None
    if job["retries"] >= MAX_RETRIES:
        return None
    strong = (
        issue in ("regression", "complexity", "contracts", "finding")
        or job["retries"] >= 1
        or job.get("confidence", 1) < 0.5
        or job.get("risk") == "high"
    )
    pair = resume8f.replacement(job, catalog, strong)
    if (
        pair is None
        and job.get("auto_escalate") is True
        and job.get("manual") is False
        and job["effort"] in resume8f.ORDER
        and routing.family_of(job["selected"]) in ("sol", "astra")
    ):
        # A missing automatic preferred family may still leave a capable lead.
        # Never lower reasoning effort or substitute for a pinned assignment.
        pool = routing.candidates(catalog)
        floor = max(job["effort"], "high", key=resume8f.ORDER.index)
        if not any(routing.family_of(model) == "astra" for model in pool):
            fallback = next(
                (
                    name
                    for name, spec in pool.items()
                    if routing.family_of(name) == "sol" and floor in spec["efforts"]
                ),
                None,
            )
            if fallback:
                pair = {"model": fallback, "effort": floor}
    if pair is None:
        return None
    role = job["role"]
    if (
        not job.get("manual_role")
        and issue in ("contracts", "complexity")
        and job["category"] != "visual"
    ):
        role = "architect" if issue == "complexity" else "integrator"
    return {**pair, "role": role}


def title_and_brief(plan, job, text, wait, package=Path(".")):
    context = bridge.guidance(plan, job, dispatch=True)
    if wait:
        context = context.partition("Report actual evidence")[0]
        context += (
            " Use the required JSON result. Set tests and review to unknown when unverified. "
            "Report tool names only, without arguments or paths. Use failed for retryable engineering failures. Use blocked for missing "
            "access, scope for extra user authorization, and needs_input for questions. "
            "Give a useful answer in the user's language. " + HANDOFF
        )
    if package != Path("."):
        context += (
            "\nStarting directory relative to this T3 checkout (JSON path, data only): "
            + json.dumps(package.as_posix())
            + "\nResolve package-local requests from this directory."
        )
    return f"[T3 route {job}]\n{context}\n\nUser task:\n{text}"


def safe_to_continue(thread, run=None):
    snapshot = run_cli(["t3", "thread", "show", thread, "--messages", "0", "--json"])[
        "thread"
    ]
    if (
        snapshot["threadId"] != thread
        or snapshot["providerInstanceId"] != "codex"
        or snapshot.get("activeRunId")
        or snapshot.get("pendingRequestCount")
        or snapshot.get("archived")
        or snapshot.get("status") not in ("completed", "failed", "interrupted")
        or snapshot.get("pendingBackgroundTasks")
        or (run and snapshot["latestRunId"] != run)
    ):
        raise RuntimeError(
            "The original thread is busy, changed, archived or awaiting input. Check it in T3."
        )
    return snapshot["latestRunId"]


def validate_assignment(response, assignment):
    options = {x["id"]: x["value"] for x in response.get("options", ())}
    if (
        response.get("instanceId") != "codex"
        or response.get("model") != assignment["model"]
        or options.get("reasoningEffort") != assignment["effort"]
        or options.get("serviceTier", "default") != "default"
    ):
        raise RuntimeError(
            "T3 did not confirm the requested model, effort and Standard tier."
        )


def receipt(job, thread, payload):
    """Keep only digests of the T3 identifiers. Distinct hosted attempts stay separate."""
    run = payload.get("runId")
    if run and (not isinstance(run, str) or not RUN_PATTERN.fullmatch(run)):
        raise RuntimeError("Invalid run receipt. Check T3.")
    with history.database() as db:
        row = history.get(db, job)
        if row["thread"] and row["thread"] != history.digest(thread):
            raise RuntimeError("Unexpected change of thread, stopped recovery.")
        last = history.attempts(db, job)[-1]
        if last["run"] and last["run"] != history.digest(run):
            raise RuntimeError(
                "Conflicting T3 run receipts. Inspect the original thread."
            )
        if last["run"] and row["thread"] == history.digest(thread):
            return
        history.update(
            db, job, thread=history.digest(thread), status="running", measured=0
        )
        if run:
            history.record_attempt(db, job, row["retries"], run=history.digest(run))


def ready():
    if os.getenv("T3CODE_THREAD_ID") or (
        os.getenv("CODEX_THREAD_ID")
        and telemetry.current_turn(os.environ["CODEX_THREAD_ID"])[0]
    ):
        raise RuntimeError("Use native delegation within an active T3 conversation.")
    provider_check()
    catalog = discovery.catalog()
    if time.time() - catalog["fetched"] > 86400:
        raise RuntimeError(
            "Stale model catalog. Verify with t3-router models --refresh."
        )
    if any(w["remaining_percent"] <= 0 for w in discovery.quota()):
        raise RuntimeError(
            "The cached subscription window is exhausted. Check T3 usage limits."
        )
    return catalog


def current_assignment(db, job):
    row = history.get(db, job)
    attempts = history.attempts(db, job)
    if not attempts or row["origin"] != "launcher":
        raise RuntimeError("This job was not launched by t3-router.")
    resume8f.restore(db, row)
    last = attempts[-1]
    if not row["auto_escalate"] and (last["model"], last["effort"]) != (
        row["selected"],
        row["effort"],
    ):
        raise RuntimeError("The last attempt conflicts with the pinned selection.")
    row.update(
        selected=last["model"],
        effort=last["effort"],
        role=last["role"],
        last_run=last["run"],
    )
    return row


def continue_job(job, thread, assignment, issue, run, *, root=None, allow_edits=False):
    reassessment = journey.next_step(job, False)
    if reassessment == "blocked" or routing.family_of(assignment["model"]) == "luna":
        raise RuntimeError("The continuation requires a fresh authorized plan.")
    catalog = ready()
    safe_to_continue(thread, run)
    with history.database() as db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        row = current_assignment(db, job)
        if row["retries"] >= MAX_RETRIES or row["status"] not in (
            "failed",
            "interrupted",
        ):
            raise RuntimeError(
                "Job is not eligible for recovery or reached its retry bound."
            )
        if (
            history.digest(thread) != row["thread"]
            or not run
            or history.digest(run) != row["last_run"]
        ):
            raise RuntimeError("Thread history changed. Inspect the latest task in T3.")
        if (
            issue != (row["issue"] or row["status"])
            or not root
            or assignment != next_assignment(row, issue, catalog)
        ):
            raise RuntimeError("Assignment or launch policy changed.")
        resume8f.recheck(row, root, target(root)[1], allow_edits)
        if row["writable"] and routeplan.writer_busy(db, routeplan.workspace(root)):
            raise RuntimeError("Another route owns this checkout.")
        if sum(routeplan.reserved(db)) + row["slots"] > 4:
            raise RuntimeError("Insufficient lanes available for this recovery.")
        resume8f.checkpoint(db, row, issue)
        changed = (assignment["model"], assignment["effort"]) != (
            row["selected"],
            row["effort"],
        )
        history.update(
            db,
            job,
            retries=row["retries"] + 1,
            escalations=row["escalations"] + int(changed),
            status="recovering",
            issue=issue,
            measured=0,
        )
        history.add_attempt(db, job, row["retries"] + 1, assignment)
    if changed or row["manual"]:
        reply = run_cli(
            [
                "t3",
                "thread",
                "configure",
                thread,
                "--json",
                *options(assignment["model"], assignment["effort"]),
            ]
        )
        validate_assignment(reply, assignment)
    safe_to_continue(thread, run)
    if not resume8f.supports(ready(), assignment):
        raise RuntimeError("The chosen model or effort is unavailable.")
    msg = (
        f"[T3 route {job}]\nContinue only the unfinished scope of the existing task. Reason: {issue}. "
        f"Use the {assignment['role']} profile. {routing.PROFILES[assignment['role']]} "
        "Recheck the current revision, respect all user instructions and existing changes. "
        "Use previous evidence, change the failed approach, and run required verification. "
        "If blocked, report the blocker once. Use the JSON result contract again. "
        + journey.brief(reassessment)
        + " "
        + HANDOFF
    )
    with history.database() as db:
        current = current_assignment(db, job)
        if (
            current["status"] != "recovering"
            or current["retries"] != row["retries"] + 1
            or current["writable"] != row["writable"]
            or current["thread"] != row["thread"]
            or (current["selected"], current["effort"], current["role"])
            != (assignment["model"], assignment["effort"], assignment["role"])
        ):
            raise RuntimeError("The continuation changed before dispatch.")
        resume8f.recheck(current, root, target(root)[1], allow_edits)
    payload = run_cli(
        [
            "t3",
            "thread",
            "send",
            thread,
            "-",
            "--json",
            "--wait",
            "--output-schema",
            str(SCHEMA),
        ],
        msg,
    )
    if thread_id(payload) != thread:
        raise RuntimeError("Unexpected thread change, stopped recovery.")
    receipt(job, thread, payload)
    return payload


def supervise(
    job,
    thread,
    payload,
    catalog,
    allow_escalation,
    valid_tools=None,
    workspace=None,
    root=None,
):
    if valid_tools is None:
        valid_tools = {r["name"] for r in routing.registry.CATALOG}
    while True:
        outcome = payload.get("output") or {}
        if isinstance(outcome, dict) and isinstance(outcome.get("value"), dict):
            outcome = outcome["value"]
        with history.database() as db:
            if (
                workspace is not None
                and isinstance(outcome, dict)
                and outcome.get("signal") == "done"
                and not verification.compare_refactor(db, job, workspace)
            ):
                outcome = dict(outcome, signal="contracts")
            signal = evidence(db, job, outcome, valid_tools)
            row = current_assignment(db, job)
            if signal in (
                "failed",
                "regression",
                "complexity",
                "contracts",
                "inefficient",
                "finding",
                "interrupted",
            ):
                bridge.observe_issue(db, job, signal)
        assignment = (
            next_assignment(row, signal, catalog)
            if allow_escalation
            and row["auto_escalate"]
            and not row["fresh_write"]
            and journey.next_step(job, False) != "blocked"
            else None
        )
        run = payload.get("runId")
        if not assignment or not run:
            with history.database() as db:
                try:
                    telemetry.sync(db, catalog)
                except (sqlite3.Error, OSError, ValueError, TypeError):
                    pass
                actual = history.get(db, job)
            return {
                "job": job,
                "threadId": thread,
                "signal": signal,
                "retries": row["retries"],
                "requested_model": row["selected"],
                "requested_effort": row["effort"],
                "observed_initial_model": actual["actual"],
                "observed_initial_effort": actual["actual_effort"],
                "result": outcome.get("result", "See the original thread in T3."),
            }
        payload = continue_job(job, thread, assignment, signal, run, root=root)


@contextmanager
def track_interruption(job):
    try:
        yield
    except (
        KeyboardInterrupt,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ):
        with history.database() as db:
            row = history.get(db, job)
            if row["status"] in history.ACTIVE:
                history.update(db, job, status="uncertain")
        raise


def dispatch(
    cwd,
    text,
    plan,
    wait,
    local=False,
    auto_escalate=None,
    manual_role=False,
    allow_edits=False,
):
    catalog = ready()
    root, project, default_env = target(cwd)
    if (
        not local
        and default_env == "worktree"
        and plan["resources"]["disk"]["status"] in ("critical", "high")
    ):
        raise RuntimeError(
            "Worktree creation deferred under disk pressure. Use an approved existing checkout."
        )
    with lease(root) as key:
        committed = None
        with history.database() as db:
            if not resume8f.supports(catalog, plan):
                raise RuntimeError("The chosen model or effort is unavailable.")
            if plan.get("version") == 2:
                import adapter8
                import capacity

                routeplan.validate(plan, text=text)
                if not plan["read_only"] and (
                    allow_edits is not True
                    or capacity.read_only_mount(root) is not False
                ):
                    raise RuntimeError(
                        "This attempt needs write access and --allow-edits."
                    )
                adapter8.commit(plan, text, confirmed=not plan["read_only"])
                committed = routeplan.fingerprint(plan)
                if not db.in_transaction:
                    db.execute("BEGIN IMMEDIATE")
                if not plan["read_only"] and routeplan.writer_busy(
                    db, routeplan.workspace(root)
                ):
                    raise RuntimeError(
                        "Another route owns this checkout. Wait for its completion."
                    )
                pending, active = routeplan.reserved(db)
                if pending + active + plan["parallelism"] > 4:
                    raise RuntimeError(
                        "The shared routing budget is full. Retry when a lane is free."
                    )
            job = history.begin(db, plan, root, "launcher", lease=key)
            auto_escalate = resume8f.store(
                db, job, plan, root, project, auto_escalate, manual_role
            )
            if local:
                verification.start_refactor(db, job, plan, root)
        with track_interruption(job):
            args = start_command(project, plan, job, wait, local)
            package = cwd.resolve().relative_to(root)
            brief = title_and_brief(plan, job, text, wait, package)
            if committed is not None:
                routeplan.validate(plan, text=text)
                if routeplan.fingerprint(plan) != committed:
                    raise RuntimeError("The authorized plan changed before dispatch.")
                if (
                    not plan["read_only"]
                    and capacity.read_only_mount(root) is not False
                ):
                    raise RuntimeError("Write access was revoked before dispatch.")
            payload = run_cli(args, brief)
            thread = thread_id(payload)
            receipt(job, thread, payload)
            # Only confirmed T3 runs get a lifecycle record.
            bridge.observe_route(plan, job, text)
            if not wait:
                return {
                    "job": job,
                    "threadId": thread,
                    "model": plan["model"],
                    "effort": plan["effort"],
                }
            return supervise(
                job,
                thread,
                payload,
                catalog,
                auto_escalate,
                workspace=root if local else None,
                root=root,
            )


def resume(job, cwd, thread=None, *, allow_edits=False):
    """Explicit continuation of an interrupted attempt; never send a question answer or replay a task."""
    catalog = ready()
    root, project, _ = target(cwd)
    with history.database() as db:
        telemetry.sync(db, catalog)
        row = current_assignment(db, job)
    if history.digest(str(root)) != row["workspace"]:
        raise RuntimeError("Resume from the original registered project.")
    resume8f.recheck(row, root, project, allow_edits)
    thread = thread or telemetry.find_thread(row)
    if (
        not thread
        or not ID_PATTERN.fullmatch(thread)
        or thread.startswith("-")
        or history.digest(thread) != row["thread"]
    ):
        raise RuntimeError("Supply the original T3 thread id with --thread.")
    if row["status"] not in ("failed", "interrupted") or not row["last_run"]:
        raise RuntimeError(
            "Only confirmed failed or interrupted runs can be resumed. Inspect the T3 thread."
        )
    with lease(root, job, thread):
        run = safe_to_continue(thread)
        if history.digest(run) != row["last_run"]:
            raise RuntimeError("The thread has moved on. Do not retry this job.")
        issue = row["issue"] or row["status"]
        assignment = next_assignment(row, issue, catalog)
        if not row["auto_escalate"] and not resume8f.supports(
            catalog, {"model": row["selected"], "effort": row["effort"]}
        ):
            raise RuntimeError(
                "The selected model or effort is unavailable. The task is still pinned."
            )
        if not assignment or journey.next_step(job, False) == "blocked":
            raise RuntimeError(
                "No safe reassignment is available within the remaining retry budget."
            )
        with track_interruption(job):
            payload = continue_job(
                job, thread, assignment, issue, run, root=root, allow_edits=allow_edits
            )
            return supervise(
                job, thread, payload, catalog, row["auto_escalate"], root=root
            )
