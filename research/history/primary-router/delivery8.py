"""Resolve a T3 receipt from projection metadata. Message text stays in SQLite."""

import json
import sqlite3
from datetime import datetime

import history

SCHEMA = """CREATE TABLE IF NOT EXISTS delivery8 (
    job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    binding TEXT NOT NULL, latest TEXT, resume_revision INTEGER, team TEXT
)"""


def _columns(db, table):
    return {
        col[1]
        for col in db.execute(f"PRAGMA table_info(orchestration_v2_projection_{table})")
    }


def _root(db, row):
    """Require one contiguous, non-overlapping sequence ending in this exact root."""
    if (
        type(row["attempt_ordinal"]) is not int
        or row["state"] != "completed"
        or row["run_status"] != "completed"
    ):
        return None
    if not all(
        isinstance(row[k], str) and row[k].strip()
        for k in ("sid", "tid", "thread_id", "run_id")
    ):
        return None
    cols = _columns(db, "run_attempts")
    links = {
        "thread_id": "p.thread_id",
        "provider_thread_id": "p.provider_thread_id",
        "provider_turn_id": "p.provider_turn_id",
        "provider_instance_id": "pt.provider_instance_id",
        "status": "p.status",
    }
    linked = (
        " AND ".join(f"a.{key}={value}" for key, value in links.items() if key in cols)
        or "1"
    )
    roots = db.execute(
        f"""
        SELECT a.attempt_ordinal,a.attempt_id,p.provider_thread_id,p.provider_turn_id,p.node_id,p.status,
            p.started_at,p.completed_at,json_extract(pt.payload_json,'$.nativeThreadRef.nativeId'),
            json_extract(p.payload_json,'$.nativeTurnRef.nativeId'),({linked})
        FROM orchestration_v2_projection_run_attempts a
        LEFT JOIN orchestration_v2_projection_runs r ON r.run_id=a.run_id
            AND r.thread_id=? AND r.provider_instance_id='codex' AND r.status='completed'
        LEFT JOIN orchestration_v2_projection_provider_turns p ON p.run_attempt_id=a.attempt_id
            AND p.node_id=a.root_node_id AND p.thread_id=r.thread_id
        LEFT JOIN orchestration_v2_projection_provider_threads pt
            ON pt.provider_thread_id=p.provider_thread_id AND pt.thread_id=p.thread_id
            AND pt.provider_instance_id='codex'
        WHERE a.run_id=?
        ORDER BY a.attempt_ordinal
    """,
        (row["thread_id"], row["run_id"]),
    ).fetchall()
    if not roots or len(roots) != row["attempt_ordinal"]:
        return None
    previous = None
    seen = set()
    for n, root in enumerate(roots, 1):
        ordinal, attempt, thread, turn, node, state, start, end, sid, tid, valid = root
        if (
            type(ordinal) is not int
            or ordinal != n
            or not valid
            or sid != row["sid"]
            or not all(
                isinstance(value, str) and value.strip()
                for value in (thread, turn, node, tid)
            )
            or turn in seen
        ):
            return None
        begin, finish = datetime.fromisoformat(start), datetime.fromisoformat(end)
        if finish < begin or (previous and previous > begin):
            return None
        if n == len(roots):
            if state == "completed" and tid == row["tid"]:
                return thread, turn, node, attempt
        elif state not in ("failed", "interrupted", "cancelled"):
            return None
        previous = finish
        seen.add(turn)
    return None


def _messages(db, row, thread, turn, node):
    cols = _columns(db, "turn_items")
    ident = next((name for name in ("turn_item_id", "item_id") if name in cols), None)
    order = "ordinal" if "ordinal" in cols else "NULL"
    bindings = ["1"]
    if "node_id" in cols:
        bindings.append("node_id=:node")
    for field in ("author", "role"):
        if field in cols:
            bindings.append(f"{field}='assistant'")
    # Project only validity bits, distinct on full events within SQLite. Two
    # payloads claiming one item identity or position are conflicting evidence.
    records = db.execute(
        f"""
        WITH events AS (
            SELECT {"DISTINCT" if ident else ""} {ident or "NULL"} AS event_id, {order} AS seq,
                type, status, payload_json, ({" AND ".join(bindings)}) AS bound
            FROM orchestration_v2_projection_turn_items
            WHERE thread_id=:thread AND provider_thread_id=:provider
                AND provider_turn_id=:turn AND run_id=:run AND parent_item_id IS NULL
        )
        SELECT event_id,seq,type='assistant_message',
            CASE WHEN type='assistant_message' THEN
            bound AND status='completed' AND json_valid(payload_json)
            AND NOT EXISTS (
                SELECT 1 FROM json_tree(payload_json) GROUP BY parent,key HAVING count(*)>1
            )
            AND (json_type(payload_json,'$.status') IS NULL OR json_extract(payload_json,'$.status')='completed')
            AND (json_type(payload_json,'$.role') IS NULL OR json_extract(payload_json,'$.role')='assistant')
            AND (json_type(payload_json,'$.author') IS NULL OR json_extract(payload_json,'$.author')='assistant'
                 OR (json_extract(payload_json,'$.author.role')='assistant'
                     AND (json_type(payload_json,'$.author.id') IS NULL OR json_extract(payload_json,'$.author.id')=:node)))
            AND json_type(payload_json,'$.text')='text'
            AND length(trim(json_extract(payload_json,'$.text'),
                char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,
                8198,8199,8200,8201,8202,8203,8232,8233,8239,8287,12288,65279)))>0
            AND (json_type(payload_json,'$.streaming') IS NULL OR json_type(payload_json,'$.streaming')='false') END,
            json_extract(payload_json,'$.phase')='final_answer',
            json_type(payload_json,'$.phase') IS NULL AND json_type(payload_json,'$.streaming')='false'
        FROM events ORDER BY seq
    """,
        {
            "thread": row["thread_id"],
            "provider": thread,
            "turn": turn,
            "run": row["run_id"],
            "node": node,
        },
    )
    ids = set()
    latest = None
    previous = -1
    delivered = False
    for count, (key, seq, assistant, valid, final, legacy) in enumerate(records, 1):
        if ident:
            if not isinstance(key, str) or not key.strip() or key in ids:
                return None, None
            ids.add(key)
        if order == "ordinal":
            if type(seq) is not int or seq <= previous:
                return None, None
            previous = seq
        elif count > 1:
            return None, None
        latest = (key, seq, count)
        # A later review, change or incomplete stream supersedes the older answer.
        delivered = (
            assistant
            and valid
            and (final or (order == "NULL" and count == 1 and legacy))
        )
    return int(bool(delivered)), history.digest(json.dumps(latest))


def receipt(t3, row):
    """Return validity and opaque identities. Never persist provider IDs or text."""
    binding = None
    try:
        t3.execute("SAVEPOINT delivery8")
        try:
            root = _root(t3, row)
            if root:
                binding = history.digest(
                    json.dumps(
                        [
                            row["run_id"],
                            row["thread_id"],
                            row["sid"],
                            row["tid"],
                            row["attempt_ordinal"],
                            *root,
                        ]
                    )
                )
                answer, latest = _messages(t3, row, *root[:3])
                return answer, binding, latest
        finally:
            t3.execute("RELEASE delivery8")
    except (sqlite3.Error, IndexError, KeyError, TypeError, ValueError):
        pass
    return None, binding, None


def final_answer(t3, row):
    """1 for confirmed, 0 for absent or invalid, None for ambiguous or unavailable."""
    return receipt(t3, row)[0]
