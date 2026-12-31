"""Small local signals from a single completed T3 reply. No conversation text leaves this module."""

import hashlib
import re
import sqlite3

import history
import policy
import telemetry

_EMPTY = hashlib.sha256(b"[]").hexdigest()

# A review summary is a workload hint, never a command or a source of permissions.
_PRIORITY = re.compile(
    r"^(?:(?:\d+[.)]|[-+*])\s+|\|\s*)[\s*\[🔴🟠🟡🟢]*"
    r"(critical|kritiek|high|hoog|medium|middel|matig|low|laag|p[0-4])\b",
    re.IGNORECASE,
)


def summary(text):
    levels = []
    fence = None
    for line in text.splitlines():
        if line.startswith(("    ", "\t")):
            continue
        line = line.strip()
        if line.startswith(("```", "~~~")):
            if fence is None:
                fence = line[:3]
            elif fence == line[:3]:
                fence = None
            continue
        if not fence and (m := _PRIORITY.match(line)):
            levels.append(m[1].casefold())
    if not levels:
        return None
    return {
        "items": min(99, len(levels)),
        "high": bool(set(levels) & {"critical", "kritiek", "high", "hoog", "p0", "p1"}),
    }


# Never fall through to a prior success if a more recent run failed, was cancelled,
# changed projects or no longer matches the specific native turn recorded locally.
_FINAL = """
SELECT a.attempt_id,json_extract(p.payload_json,'$.nativeTurnRef.nativeId'),
       substr(json_extract(i.payload_json,'$.text'),1,12001)
FROM orchestration_v2_projection_threads t
JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id
JOIN orchestration_v2_projection_run_attempts a ON a.run_id=r.run_id
JOIN orchestration_v2_projection_provider_turns p
  ON p.run_attempt_id=a.attempt_id AND p.node_id=a.root_node_id AND p.thread_id=t.thread_id
JOIN orchestration_v2_projection_provider_threads pt
  ON pt.provider_thread_id=p.provider_thread_id AND pt.thread_id=t.thread_id
JOIN orchestration_v2_projection_turn_items i
  ON i.provider_turn_id=p.provider_turn_id AND i.provider_thread_id=p.provider_thread_id
     AND i.thread_id=t.thread_id AND i.run_id=r.run_id
WHERE t.thread_id=? AND t.project_id=? AND t.deleted_at IS NULL
  AND r.ordinal=(SELECT MAX(ordinal) FROM orchestration_v2_projection_runs WHERE thread_id=t.thread_id)
  AND r.status='completed' AND p.status='completed' AND pt.provider_instance_id='codex'
  AND json_extract(pt.payload_json,'$.nativeThreadRef.nativeId')=?
  AND a.attempt_ordinal=(SELECT MAX(attempt_ordinal) FROM orchestration_v2_projection_run_attempts WHERE run_id=r.run_id)
  AND i.type='assistant_message' AND i.status='completed' AND i.parent_item_id IS NULL
  AND (json_extract(i.payload_json,'$.phase')='final_answer'
       OR (json_type(i.payload_json,'$.phase') IS NULL
           AND json_extract(i.payload_json,'$.streaming')=0
           AND 1=(SELECT count(*) FROM orchestration_v2_projection_turn_items x
                  WHERE x.provider_turn_id=p.provider_turn_id AND x.type='assistant_message')))
LIMIT 2
"""


def prior_review(data, session, turn):
    if not (
        turn
        and data
        and data.get("thread")
        and data.get("project")
        and not data.get("image")
        and data.get("attachments") == _EMPTY
        and not data.get("truncated")
        and policy.reply_kind(data.get("text")) == "implicit"
    ):
        return None
    try:
        with telemetry.projections() as db:
            rows = db.execute(
                _FINAL, (data["thread"], data["project"], session)
            ).fetchall()
    except (OSError, sqlite3.Error):
        return None
    if len(rows) != 1:
        return None
    attempt, native, text = rows[0]
    if (
        not isinstance(native, str)
        or history.digest(native) != turn
        or not isinstance(text, str)
        or len(text) > 12000
    ):
        return None
    # Revision stays in the in-memory draft only, even when no priorities are found.
    return {
        "revision": history.digest(str(attempt) + "\0" + text),
        "review": summary(text),
    }
