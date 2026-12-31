"""Conservative, turn-level Codex metering. No messages or context-window usage."""

import json
import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import cost7
import history
from telemetry import TERMINAL

# Read the provider's final turn counter, never the running context or a run sum.
# The same projection and identity are used for both lead and child turns.
_TURN = """
    p.provider_thread_id, p.provider_turn_id, p.started_at, p.completed_at, p.status,
    json_extract(pt.payload_json,'$.nativeThreadRef.nativeId') sid,
    json_extract(p.payload_json,'$.nativeTurnRef.nativeId') tid,
    json_extract(p.payload_json,'$.model') model,
    json_extract(p.payload_json,'$.turnTokenUsage') usage
"""
_ROOTS = f"""
SELECT a.attempt_ordinal, a.root_node_id, a.status attempt_status,
       r.status run_status, json_extract(r.payload_json,'$.modelSelection.options') options,
       {_TURN}
FROM orchestration_v2_projection_runs r
LEFT JOIN orchestration_v2_projection_run_attempts a
  ON a.run_id=r.run_id AND a.thread_id=r.thread_id AND a.provider_instance_id='codex'
LEFT JOIN orchestration_v2_projection_provider_turns p
  ON p.run_attempt_id=a.attempt_id AND p.node_id=a.root_node_id
 AND p.thread_id=a.thread_id AND p.provider_thread_id=a.provider_thread_id
LEFT JOIN orchestration_v2_projection_provider_threads pt
  ON pt.provider_thread_id=p.provider_thread_id AND pt.thread_id=p.thread_id
 AND pt.provider_instance_id='codex'
WHERE r.run_id=? AND r.thread_id=? AND r.provider_instance_id='codex'
ORDER BY a.attempt_ordinal
"""
_CHILDREN = f"""
SELECT s.subagent_id, s.status child_status, s.child_thread_id,
       json_extract(s.payload_json,'$.modelSelection.options') options,
       (SELECT count(*) FROM orchestration_v2_projection_subagents other
        WHERE other.provider_thread_id=s.provider_thread_id) bindings,
       {_TURN}
FROM orchestration_v2_projection_subagents s
LEFT JOIN orchestration_v2_projection_provider_threads pt
  ON pt.provider_thread_id=s.provider_thread_id AND pt.thread_id=s.child_thread_id
 AND pt.provider_instance_id='codex' AND s.origin='provider_native'
 AND s.driver='codex' AND s.provider_instance_id='codex' AND s.thread_id<>s.child_thread_id
LEFT JOIN orchestration_v2_projection_provider_turns p
  ON p.provider_thread_id=pt.provider_thread_id AND p.thread_id=pt.thread_id
 AND p.run_attempt_id IS NULL
WHERE s.run_id=? AND s.thread_id=? AND s.parent_node_id=?
ORDER BY s.provider_thread_id,p.started_at
"""
_SPEED = {
    "default": "standard",
    "standard": "standard",
    "priority": "fast",
    "fast": "fast",
    "ultrafast": "ultrafast",
}


def _speed(options):
    opts = json.loads(options or "[]")
    if not isinstance(opts, list):
        return None
    tiers = [
        o.get("value")
        for o in opts
        if isinstance(o, dict) and o.get("id") == "serviceTier"
    ]
    return (
        _SPEED.get(tiers[0]) if len(tiers) == 1 and isinstance(tiers[0], str) else None
    )


def _interval(row):
    if row["status"] not in TERMINAL or not all(
        isinstance(row[k], str) and row[k]
        for k in ("provider_thread_id", "provider_turn_id", "sid", "tid")
    ):
        raise ValueError("Incomplete turn")
    start, end = (
        datetime.fromisoformat(row[k]) for k in ("started_at", "completed_at")
    )
    if start.tzinfo is None or end.tzinfo is None or end < start:
        raise ValueError("Uncertain turn boundaries")
    return start, end


def _record(db, job, row, role, retry, interval):
    model = row["model"]
    speed = _speed(row["options"])
    day, end_day = (
        t.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
        for t in interval
    )
    promo = cost7.CAT["ultrafast_purchased_promo"]
    if (
        speed == "ultrafast"
        and model in promo["models"]
        and day < promo["until_exclusive_pacific"] <= end_day
    ):
        # No per-period split is available. Preserve usage without a price.
        speed = None
    src = json.loads(row["usage"] or "{}")
    usage = None
    children = None
    if isinstance(src, dict) and src.get("usageScope") == "main_agent":
        children = src.get("hasSubagents")
        if (
            src.get("usageStatus") == "complete"
            and src.get("models", [model]) == [model]
            and isinstance(model, str)
            and re.fullmatch(r"gpt-[a-z0-9.-]{1,48}", model)
            and src.get("cacheCreationTokens", 0) == 0
        ):
            usage = {
                k: src.get(k)
                for k in ("inputTokens", "cachedInputTokens", "outputTokens")
            }
            if "reasoningTokens" in src:
                usage["reasoningOutputTokens"] = src["reasoningTokens"]
            counts = cost7.numbers(usage)
            if None in counts[:3] or ("reasoningTokens" in src and counts[3] is None):
                usage = None
            elif "totalTokens" in src:
                total = src["totalTokens"]
                if type(total) is not int or total != counts[0] + counts[2]:
                    usage = None
                else:
                    usage["totalTokens"] = total
    complete = (
        usage is not None
        and speed is not None
        and role != "other"
        and type(children) is bool
    )
    event = json.dumps(
        ["t3", row["provider_thread_id"], row["provider_turn_id"]],
        separators=(",", ":"),
    )
    cost7.record(
        db,
        job,
        event,
        model,
        role,
        speed,
        usage,
        retry=retry,
        complete=complete,
        day=day,
    )
    return complete, children


def _helpers(db, t3, job, root, ids, retry, interval, expected):
    from gui import children

    rows = t3.execute(_CHILDREN, (*ids, root["root_node_id"])).fetchall()
    if not rows or expected is not True:
        return not rows and expected is False
    roles = children._roles(root["sid"], [r["sid"] for r in rows if r["bindings"] == 1])
    last = {}
    seen = set()
    complete = True
    for row in rows:
        try:
            start, end = _interval(row)
        except (ValueError, TypeError):
            complete = False
            continue
        sid = row["sid"]
        if (
            row["bindings"] != 1
            or row["child_status"] not in TERMINAL
            or (sid, row["tid"]) in seen
            or sid == root["sid"]
            or row["provider_thread_id"] == root["provider_thread_id"]
            or start < last.get(sid, interval[0])
            or end > interval[1]
        ):
            complete = False
            continue
        seen.add((sid, row["tid"]))
        last[sid] = end
        role = roles.get(sid)
        if role not in (
            "scout",
            "analyst",
            "reviewer",
            "visual",
            "engineer",
            "ui_writer",
        ):
            role = "other"
        covered, nested = _record(db, job, row, role, retry, (start, end))
        complete &= covered and nested is False
    return complete


def _collect(db, t3, job, row):
    ids = (row["run_id"], row["thread_id"])
    roots = t3.execute(_ROOTS, ids).fetchall()
    if (
        not roots
        or roots[0]["sid"] != row["sid"]
        or roots[0]["tid"] != row["tid"]
        or roots[0]["status"] != row["state"]
        or roots[-1]["run_status"] != row["run_status"]
        or roots[-1]["status"] != row["run_status"]
    ):
        return False
    intervals = []
    seen = set()
    for n, r in enumerate(roots, 1):
        start, end = _interval(r)
        if (
            r["attempt_ordinal"] != n
            or r["status"] != r["attempt_status"]
            or r["sid"] != row["sid"]
            or r["tid"] in seen
            or intervals
            and (start < intervals[-1][1] or roots[n - 2]["status"] == "completed")
        ):
            return False
        if (
            n > 1
            and db.execute(
                "SELECT 1 FROM jobs WHERE session=? AND turn=? AND id<>?",
                (history.digest(r["sid"]), history.digest(r["tid"]), job),
            ).fetchone()
        ):
            return False
        intervals.append((start, end))
        seen.add(r["tid"])
    complete = True
    for root, interval in zip(roots, intervals):
        retry = root["attempt_ordinal"] > 1
        covered, expected = _record(db, job, root, "lead", retry, interval)
        complete &= covered
        complete &= _helpers(db, t3, job, root, ids, retry, interval, expected)
    return complete


def capture(db, t3, job_id, row):
    """Only close a bound terminal prompt. Never change task quality or retry state."""
    if row["run_status"] not in TERMINAL or row["attempt_ordinal"] != 1:
        return
    job = db.execute(
        """SELECT j.session,j.turn,j.thread FROM jobs j JOIN costs7 c ON j.id=c.job
        WHERE j.id=? AND j.origin='prompt' AND c.closed=0""",
        (job_id,),
    ).fetchone()
    if (
        not job
        or not row["sid"]
        or not row["tid"]
        or job[0] != history.digest(row["sid"])
        or job[1] != history.digest(row["tid"])
        or job[2]
        and job[2] != history.digest(row["thread_id"])
    ):
        return
    try:
        # Keep attempt and helper queries on one read-only projection snapshot.
        t3.execute("SAVEPOINT meter7")
        try:
            complete = _collect(db, t3, job_id, row)
        finally:
            t3.execute("RELEASE meter7")
    except (sqlite3.Error, TypeError, ValueError, OverflowError, RuntimeError):
        complete = False
    cost7.close(db, job_id, complete=complete)
