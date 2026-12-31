"""Read numeric T3 projections only. The T3 database is never opened for writing."""

import json
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime

import history
import outcome
import outcomes6
import registry
import verification
from discovery import T3


@contextmanager
def projections():
    path = T3 / "statev2.sqlite"
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.35)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row
        yield db


def since(timestamp):
    return (
        datetime.fromtimestamp(timestamp, UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def transfer(row, catalog):
    """The provider model is observed. Reasoning is taken from the run's explicit selection."""
    fields = {}
    actual = row["model"]
    supported = catalog["models"].get(actual)
    if supported:
        fields["actual"] = actual
        options = json.loads(row["options"] or "[]") or []
        effort = next(
            (o["value"] for o in options if o["id"] == "reasoningEffort"), None
        )
        if effort in supported["efforts"]:
            fields["actual_effort"] = effort
    used, maximum = row["used"], row["maximum"]
    if isinstance(used, int) and isinstance(maximum, int) and maximum > 0 and used >= 0:
        fields["context_percent"] = round(100 * used / maximum, 2)
    if row["started"] and row["ended"]:
        duration = datetime.fromisoformat(row["ended"]) - datetime.fromisoformat(
            row["started"]
        )
        fields["elapsed"] = round(max(0, duration.total_seconds()), 3)
    usage = (row["input"], row["cached"], row["output"])
    if (
        row["coverage"] == "complete"
        and all(type(n) is int and n >= 0 for n in usage)
        and usage[0] >= usage[1]
    ):
        fields.update(input=usage[0], cached=usage[1], output=usage[2])
    if row["state"] in ("failed", "completed", "cancelled", "interrupted"):
        fields.update(status=row["state"], measured=1)
    return fields


QUERY = """
SELECT p.thread_id, r.run_id, r.status run_status, a.attempt_ordinal, p.status state, p.started_at started, p.completed_at ended,
       json_extract(p.payload_json,'$.tokenUsage.usedTokens') used,
       json_extract(p.payload_json,'$.tokenUsage.maxTokens') maximum,
       json_extract(pt.payload_json,'$.nativeThreadRef.nativeId') sid,
       json_extract(p.payload_json,'$.nativeTurnRef.nativeId') tid,
       json_extract(p.payload_json,'$.model') model,
       json_extract(r.payload_json,'$.modelSelection.model') requested,
       json_extract(r.payload_json,'$.modelSelection.options') options,
       json_extract(p.payload_json,'$.turnTokenUsage.usageStatus') coverage,
       json_extract(p.payload_json,'$.turnTokenUsage.inputTokens') input,
       json_extract(p.payload_json,'$.turnTokenUsage.cachedInputTokens') cached,
       json_extract(p.payload_json,'$.turnTokenUsage.outputTokens') output
FROM orchestration_v2_projection_provider_turns p
JOIN orchestration_v2_projection_provider_threads pt USING(provider_thread_id)
JOIN orchestration_v2_projection_run_attempts a ON a.attempt_id=p.run_attempt_id
JOIN orchestration_v2_projection_runs r ON r.run_id=a.run_id
WHERE pt.provider_instance_id='codex' AND p.started_at>=? AND p.node_id=a.root_node_id
ORDER BY p.started_at
"""


def native_reference(thread):
    with projections() as t3:
        row = t3.execute(
            """SELECT json_extract(payload_json,'$.nativeThreadRef.nativeId')
            FROM orchestration_v2_projection_provider_threads WHERE thread_id=? AND provider_instance_id='codex'
            ORDER BY updated_at DESC LIMIT 1""",
            (thread,),
        ).fetchone()
        return row[0] if row else None


def current_turn(session):
    with projections() as t3:
        result = t3.execute(
            """SELECT p.thread_id, json_extract(p.payload_json,'$.nativeTurnRef.nativeId')
            FROM orchestration_v2_projection_provider_threads pt JOIN orchestration_v2_projection_provider_turns p
            USING(provider_thread_id) WHERE pt.provider_instance_id='codex'
            AND json_extract(pt.payload_json,'$.nativeThreadRef.nativeId')=? AND p.completed_at IS NULL
            ORDER BY p.started_at DESC LIMIT 1""",
            (session,),
        ).fetchone()
        return tuple(result) if result else (None, None)


TERMINAL = ("failed", "completed", "cancelled", "interrupted")


def find_thread(job):
    """Match only the non-secret, unique launcher title. Never read project titles or messages."""
    with projections() as t3:
        rows = t3.execute(
            """SELECT t.thread_id FROM orchestration_v2_projection_threads t
             WHERE t.title=? AND t.created_at>=? AND t.provider_instance_id='codex'
             AND t.deleted_at IS NULL LIMIT 2""",
            (f"Router · {job['role']} · {job['id']}", since(job["created"] - 5)),
        ).fetchall()
    return rows[0][0] if len(rows) == 1 else None


def run_identity(thread):
    with projections() as t3:
        rows = t3.execute(
            """SELECT run_id,status FROM orchestration_v2_projection_runs
          WHERE thread_id=? AND provider_instance_id='codex' ORDER BY ordinal""",
            (thread,),
        ).fetchall()
    return [dict(row) for row in rows]


def active_in(scope, ignore_thread=None):
    """Best-effort cross-check with chats started outside the CLI, including existing worktrees."""
    from pathlib import Path

    with projections() as t3:
        rows = t3.execute("""SELECT DISTINCT r.thread_id,coalesce(json_extract(t.payload_json,'$.worktreePath'),
            project.workspace_root) workspace FROM orchestration_v2_projection_runs r
            JOIN orchestration_v2_projection_threads t USING(thread_id)
            JOIN projection_projects project USING(project_id)
            WHERE r.completed_at IS NULL AND r.status NOT IN ('failed','completed','cancelled','interrupted')
            AND t.deleted_at IS NULL""")
        for r in rows:
            if r["workspace"] and r["thread_id"] != ignore_thread:
                other = Path(r["workspace"]).resolve()
                if other.is_relative_to(scope) or scope.is_relative_to(other):
                    return True
    return False


def completion(db, job):
    """Distinguish provider termination from verified task delivery."""
    issue = verification.assessment(db, job, job["tests"], job["review"])
    if issue in ("regression", "finding", "contracts"):
        return {
            "status": "failed",
            "issue": issue,
            "regression": max(job["regression"], int(issue == "regression")),
        }
    if issue or job["issue"] or job["status"] == "verifying":
        return {"status": "unverified"}
    if job["origin"] == "prompt" and verification.has_table(db, "route_outcomes"):
        row = db.execute(
            """SELECT r.planned_roles,r.observed_roles,d.observed,d.completed,d.failed,
            j.writable,e.state FROM route_outcomes r JOIN jobs j ON j.id=r.job
            LEFT JOIN delegations d ON d.job=j.id LEFT JOIN turn_evidence e ON e.job=j.id WHERE r.job=?""",
            (job["id"],),
        ).fetchone()
        if (
            row is None
            and verification.has_table(db, "observation4")
            and db.execute(
                "SELECT 1 FROM observation4 WHERE job=?", (job["id"],)
            ).fetchone()
        ):
            return {"status": "unverified"}
        if row and outcomes6.blocks_delivery(row):
            return {"status": "unverified"}
    return {"status": "completed"}


def roll_up(db, job):
    attempts = history.attempts(db, job["id"])
    if not attempts:
        return
    first, last = attempts[0], attempts[-1]
    fields = {key: first[key] for key in ("actual", "actual_effort")}
    for key in ("elapsed", "input", "output", "cached"):
        values = [a[key] for a in attempts]
        fields[key] = sum(values) if all(v is not None for v in values) else None
    fields["context_percent"] = last["context_percent"]
    fields["provider_retries"] = sum(a["provider_retries"] for a in attempts)
    fields["mixed"] = int(
        any(a["mixed"] for a in attempts)
        or len({a["actual"] for a in attempts if a["actual"]}) > 1
    )
    complete = all(a["state"] in TERMINAL for a in attempts)
    fields["measured"] = int(complete)
    # Transport success cannot clear a failed test, blocked review or structured response.
    if (
        complete
        and not last["signal"]
        and job["status"] in (*history.ACTIVE, "stale", "uncertain")
    ):
        if last["state"] == "completed":
            fields.update(completion(db, job))
        else:
            fields["status"] = last["state"]
    if any(job[k] != v for k, v in fields.items()):
        history.update(db, job["id"], **fields)


# A native agent can have a T3 child thread too. Origin identifies native work,
# and parent_node_id ties it to a particular root attempt, including on retries.
NATIVE_CHILDREN = """
WITH root AS (
    SELECT p.thread_id, p.node_id, p.provider_thread_id, a.run_id,
        CASE WHEN json_valid(pt.payload_json)
             THEN json_extract(pt.payload_json, '$.nativeThreadRef.nativeId') END parent
    FROM orchestration_v2_projection_provider_turns p
    JOIN orchestration_v2_projection_provider_threads pt USING (provider_thread_id, thread_id)
    JOIN orchestration_v2_projection_run_attempts a
        ON a.attempt_id=p.run_attempt_id AND a.root_node_id=p.node_id
    JOIN orchestration_v2_projection_runs r ON r.run_id=a.run_id AND r.thread_id=p.thread_id
    WHERE p.thread_id=? AND pt.provider_instance_id='codex' AND r.provider_instance_id='codex'
        AND CASE WHEN json_valid(p.payload_json)
                 THEN json_extract(p.payload_json, '$.nativeTurnRef.nativeId') END=?
), direct AS (
    SELECT root.parent, s.status, s.started_at, s.completed_at, s.subagent_id,
        CASE WHEN json_valid(ct.payload_json)
             THEN json_extract(ct.payload_json, '$.nativeThreadRef.nativeId') END child,
        CASE WHEN json_valid(s.payload_json) THEN s.payload_json END metadata
    FROM root
    JOIN orchestration_v2_projection_subagents s ON s.parent_node_id=root.node_id
        AND s.thread_id=root.thread_id AND s.run_id=root.run_id
    LEFT JOIN orchestration_v2_projection_provider_threads ct
        ON ct.provider_thread_id=s.provider_thread_id AND ct.thread_id=s.child_thread_id
        AND ct.provider_instance_id='codex'
    WHERE (SELECT COUNT(*) FROM root)=1
        AND (SELECT COUNT(*) FROM orchestration_v2_projection_provider_turns other
             WHERE other.thread_id=root.thread_id AND other.node_id=root.node_id)=1
        AND s.origin='provider_native' AND s.driver='codex' AND s.provider_instance_id='codex'
        AND s.child_thread_id IS NOT root.thread_id
        AND s.provider_thread_id IS NOT root.provider_thread_id
        AND s.started_at IS NOT NULL
)
"""


def peak_helpers(intervals):
    """Peak overlapping direct child lifetimes. Endpoints that touch do not overlap."""
    events = []
    try:
        for start, end in intervals:
            a, b = datetime.fromisoformat(start), datetime.fromisoformat(end)
            if a.tzinfo is None or b.tzinfo is None or b <= a:
                return None
            events.extend(((a, 1), (b, -1)))
    except (TypeError, ValueError):
        return None
    active = peak = 0
    for _, delta in sorted(events):
        active += delta
        peak = max(active, peak)
    return peak


def native_activity(t3, thread, turn):
    """Missing or ambiguous projections do not mean zero observations."""
    if not thread or not turn:
        return None
    try:
        result = t3.execute(
            NATIVE_CHILDREN
            + """
            SELECT count(*), coalesce(sum(status='completed'),0), coalesce(sum(status='failed'),0),
                   json_group_array(json_array(started_at,completed_at))
            FROM direct
            HAVING (SELECT count(*) FROM root)=1 AND
              (SELECT count(*) FROM root r JOIN orchestration_v2_projection_provider_turns p
               ON p.thread_id=r.thread_id AND p.node_id=r.node_id)=1
            """,
            (thread, turn),
        ).fetchone()
        if result is not None:
            return (*result[:3], peak_helpers(json.loads(result[3])))
    except (sqlite3.Error, ValueError, TypeError):
        pass
    return None


def record_team(db, t3, job, row):
    """Only store final counts on an unambiguous single-attempt native turn."""
    if (
        not row["tid"]
        or row["run_status"] not in TERMINAL
        or row["attempt_ordinal"] != 1
    ):
        return
    try:
        counts = native_activity(t3, row["thread_id"], row["tid"])
        if counts:
            if db.execute(
                "SELECT 1 FROM route_outcomes WHERE job=? AND observed_roles IS NULL",
                (job["id"],),
            ).fetchone():
                from gui.children import observed

                actual = observed(t3, row["thread_id"], row["tid"]) if counts[0] else []
                if len(actual) == counts[0]:
                    db.execute(
                        "UPDATE route_outcomes SET observed_roles=? WHERE job=?",
                        (json.dumps(actual), job["id"]),
                    )
            db.execute(
                "UPDATE delegations SET observed=?,completed=?,failed=? WHERE job=?",
                (*counts[:3], job["id"]),
            )
            db.execute(
                "UPDATE turn_evidence SET peak_helpers=? WHERE job=?",
                (counts[3], job["id"]),
            )
    except sqlite3.Error:
        # Keep lead metrics if the installed T3 version cannot link children.
        return


def finalize_prompt(db, t3, job, row, catalog):
    if (
        row["attempt_ordinal"] != 1
        or (job["thread"] and job["thread"] != history.digest(row["thread_id"]))
        or row["state"] in TERMINAL
        and row["state"] != row["run_status"]
        or row["run_status"] in TERMINAL
        and row["run_status"] != row["state"]
    ):
        return False
    delivered = None
    expected = None
    fields = transfer(row, catalog)
    record_team(db, t3, job, row)
    if row["run_status"] not in TERMINAL:
        fields.pop("status", None)
        fields.pop("measured", None)
    if job["status"] in (
        "failed",
        "blocked",
        "unverified",
        "released",
        "interrupted",
        "cancelled",
    ):
        fields.pop("status", None)
    elif fields.get("status") == "completed":
        fields.update(completion(db, job))
        if fields["status"] == "completed":
            fields["phase"] = "delivery"
    if fields.get("measured") and verification.has_table(db, "observation4"):
        import evidence4

        delivered = evidence4.final_answer(t3, row)
        expected = db.execute(
            "SELECT 1 FROM observation4 WHERE job=?", (job["id"],)
        ).fetchone()
        if (delivered == 0 or (expected and delivered is None)) and fields.get(
            "status"
        ) == "completed":
            fields.update(status="unverified", phase="verification")
        db.execute(
            "UPDATE observation4 SET final_answer=?,package_counts=NULL,reassessments=NULL WHERE job=?",
            (delivered, job["id"]),
        )
    history.update(db, job["id"], thread=history.digest(row["thread_id"]), **fields)
    if fields.get("measured") and verification.has_table(db, "observation4"):
        import coordinator4

        try:
            coordinator4.finish(
                db, t3, history.get(db, job["id"]), row, delivered, catalog
            )
        except (sqlite3.Error, OSError, KeyError, ValueError, TypeError):
            pass
        if fields.get("status") == "completed" and expected:
            proof = db.execute(
                """SELECT r.planned_roles,a.package_counts,a.reassessments
                   FROM observation4 a JOIN route_outcomes r ON r.job=a.job WHERE a.job=?""",
                (job["id"],),
            ).fetchone()
            # A matching role alone cannot attest the helper's identity, model or effort.
            if (
                proof
                and outcomes6.roles(proof["planned_roles"])
                and not outcomes6.packages_confirmed(proof)
            ):
                history.update(db, job["id"], status="unverified", phase="verification")
    return True


def sync(db, catalog):
    """Correlate by exact T3 run ID or Codex session/turn pair. Never infer tokens from model size."""
    jobs = db.execute(
        """SELECT * FROM jobs WHERE measured=0 AND
        (thread IS NOT NULL OR session IS NOT NULL OR origin='launcher') AND created>?
        ORDER BY created DESC LIMIT 200""",
        (time.time() - 7 * 86400,),
    ).fetchall()
    if not jobs:
        return 0
    by_turn = {
        (r["session"], r["turn"]): r
        for r in jobs
        if r["turn"] and r["origin"] != "launcher"
    }
    by_run = {}
    for job in jobs:
        if job["origin"] != "launcher":
            continue
        attempts = history.attempts(db, job["id"])
        if any(a["run"] is None for a in attempts):
            thread = find_thread(job)
            if thread and (
                not job["thread"] or job["thread"] == history.digest(thread)
            ):
                actual_runs = run_identity(thread)
                # A later human message must never be treated as an automatic retry.
                if len(actual_runs) == len(attempts) and all(
                    a["run"] == history.digest(r["run_id"])
                    for a, r in zip(attempts[:-1], actual_runs)
                ):
                    last = attempts[-1]
                    if not job["thread"]:
                        history.update(db, job["id"], thread=history.digest(thread))
                    # An interrupted retry without a receipt cannot be confidently attributed.
                    if last["ordinal"] == 0 and not last["run"]:
                        last["run"] = history.digest(actual_runs[0]["run_id"])
                        history.record_attempt(db, job["id"], 0, run=last["run"])
        for a in attempts:
            if a["run"]:
                by_run[a["run"]] = (job, a["ordinal"])
    if not by_run and not by_turn:
        return 0
    count = 0
    batches = {}
    prompts = {}
    with projections() as t3:
        for row in t3.execute(QUERY, (since(jobs[-1]["created"] - 120),)):
            sid, tid, thread, run = (
                history.digest(row[k]) for k in ("sid", "tid", "thread_id", "run_id")
            )
            job = by_turn.get((sid, tid))
            if run in by_run:
                job, n = by_run[run]
                if job["thread"] and thread != job["thread"]:
                    continue
                batches.setdefault(run, []).append(row)
            elif job:
                prompts.setdefault((sid, tid), []).append(row)
                continue
            else:
                continue
            count += 1
        for identity, rows in prompts.items():
            if len(rows) == 1 and finalize_prompt(
                db, t3, by_turn[identity], rows[0], catalog
            ):
                count += 1
        changed = set()
        for run, rows in batches.items():
            job, n = by_run[run]
            rows.sort(key=lambda r: r["attempt_ordinal"])
            last = rows[-1]
            state = last["run_status"] if last["run_status"] in TERMINAL else "running"
            fields = combine_usage(rows, catalog)
            if n == 0 and len(rows) == 1 and not job["retries"]:
                record_team(db, t3, job, last)
            elif n > 0:
                db.execute(
                    "UPDATE turn_evidence SET peak_helpers=NULL WHERE job=?",
                    (job["id"],),
                )
                db.execute(
                    "UPDATE delegations SET observed=NULL,completed=NULL,failed=NULL WHERE job=?",
                    (job["id"],),
                )
            history.record_attempt(db, job["id"], n, state=state, **fields)
            if (
                job["status"] in ("uncertain", "stale")
                and n == job["retries"]
                and state == "completed"
            ):
                recover_labels(t3, db, job, last["run_id"])
            changed.add(job["id"])
    for job_id in changed:
        roll_up(db, history.get(db, job_id))
    return count


def combine_usage(rows, catalog):
    measurements = [transfer(row, catalog) for row in rows]
    fields = {key: measurements[0].get(key) for key in ("actual", "actual_effort")}
    fields["context_percent"] = measurements[-1].get("context_percent")
    fields["provider_retries"] = len(rows) - 1
    fields["mixed"] = int(len({row["model"] for row in rows}) > 1)
    for key in ("elapsed", "input", "output", "cached"):
        values = [data.get(key) for data in measurements]
        fields[key] = sum(values) if all(v is not None for v in values) else None
    return fields


def recover_labels(t3, db, job, run):
    """Only take controlled evidence from our exact interrupted run. Never select its result text."""
    result = t3.execute(
        """SELECT json_extract(payload_json,'$.output.value.signal') signal,
          json_extract(payload_json,'$.output.value.tests') tests,
          json_extract(payload_json,'$.output.value.review') review,
          json_extract(payload_json,'$.output.value.tools') tools
          FROM orchestration_v2_projection_runs WHERE run_id=? AND provider_instance_id='codex'""",
        (run,),
    ).fetchone()
    if not result or result["signal"] is None or job["feedback"]:
        return
    try:
        labels = dict(result)
        labels["tools"] = json.loads(labels["tools"] or "[]")
        outcome.evidence(db, job["id"], labels, {r["name"] for r in registry.CATALOG})
    except (ValueError, TypeError, RuntimeError):
        history.update(db, job["id"], status="unverified")


def workload(session=None, turn=None):
    """Count other running turns plus workers without a live provider turn."""
    with projections() as db:
        return db.execute(
            """
         WITH live AS (
           SELECT thread_id,provider_thread_id,payload_json FROM orchestration_v2_projection_provider_turns
           WHERE completed_at IS NULL AND status NOT IN ('completed','cancelled','failed','interrupted')
         )
         SELECT
          (SELECT count(*) FROM live p WHERE NOT EXISTS (
              SELECT 1 FROM orchestration_v2_projection_provider_threads pt
              WHERE ? IS NOT NULL AND ? IS NOT NULL AND pt.provider_thread_id=p.provider_thread_id
              AND pt.thread_id=p.thread_id AND pt.provider_instance_id='codex'
              AND json_extract(pt.payload_json,'$.nativeThreadRef.nativeId')=?
              AND json_extract(p.payload_json,'$.nativeTurnRef.nativeId')=?))
          + (SELECT count(*) FROM orchestration_v2_projection_subagents s
             WHERE s.completed_at IS NULL AND s.status NOT IN ('completed','cancelled','failed','interrupted')
             AND NOT EXISTS (SELECT 1 FROM live p WHERE p.thread_id=s.child_thread_id))
        """,
            (session or None, turn or None, session, turn),
        ).fetchone()[0]


def selection(row, catalog):
    requested = row["requested"]
    if requested not in catalog["models"]:
        return {"requested": None, "requested_effort": None}
    options = json.loads(row["options"] or "[]") or []
    effort = next(
        (opt.get("value") for opt in options if opt.get("id") == "reasoningEffort"),
        None,
    )
    return {
        "requested": requested,
        "requested_effort": effort
        if effort in catalog["models"][requested]["efforts"]
        else None,
    }


def active(catalog):
    with projections() as t3:
        # A provider-native worker can have a T3 child thread, too.
        has_origin = any(
            col[1] == "origin"
            for col in t3.execute(
                "PRAGMA table_info(orchestration_v2_projection_subagents)"
            )
        )
        origin = "origin" if has_origin else "'provider_native'"
        workers = t3.execute(f"""SELECT thread_id,child_thread_id,started_at,{origin} AS source,
            coalesce(json_extract(payload_json,'$.modelSelection.model'),json_extract(payload_json,'$.model')) requested,
            json_extract(payload_json,'$.modelSelection.options') options
            FROM orchestration_v2_projection_subagents
            WHERE provider_instance_id='codex' AND completed_at IS NULL
            AND status NOT IN ('completed','cancelled','failed','interrupted')""").fetchall()
        children = {r["child_thread_id"]: r for r in workers if r["child_thread_id"]}
        seen = set()
        current = QUERY.replace(
            "AND p.node_id=a.root_node_id", "AND p.completed_at IS NULL"
        )
        now = time.time()
        rows = []
        for r in t3.execute(current, (since(now - 7 * 86400),)):
            if r["state"] not in TERMINAL:
                child = children.get(r["thread_id"])
                seen.add(r["thread_id"])
                rows.append(
                    dict(
                        thread=history.digest(r["thread_id"])[:10],
                        kind=(
                            "native"
                            if child["source"] == "provider_native"
                            else "delegated"
                        )
                        if child
                        else "lead",
                        **selection(child or r, catalog),
                        **transfer(r, catalog),
                        duration_s=round(
                            now - datetime.fromisoformat(r["started"]).timestamp()
                        ),
                    )
                )
        for r in workers:
            if r["child_thread_id"] in seen:
                continue
            rows.append(
                dict(
                    thread=history.digest(r["child_thread_id"] or r["thread_id"])[:10],
                    kind="native" if r["source"] == "provider_native" else "delegated",
                    **selection(r, catalog),
                    duration_s=round(
                        now - datetime.fromisoformat(r["started_at"]).timestamp()
                    )
                    if r["started_at"]
                    else None,
                )
            )
        return rows
