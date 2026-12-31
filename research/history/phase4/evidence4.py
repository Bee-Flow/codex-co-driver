"""Private, bounded observations. Execution is never a label for a guessed intent."""

import json
import sqlite3
import statistics
from collections import Counter, defaultdict

import history
import ranking4
import verification

SCHEMA = """CREATE TABLE IF NOT EXISTS observation4 (
 job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
 version TEXT, consultation INTEGER, ms REAL, input INTEGER, cached INTEGER, output INTEGER,
 inferred TEXT, proposed TEXT, would_consult INTEGER, final_answer INTEGER,
 reassessments INTEGER, package_counts TEXT
)"""


def record(db, job, plan):
    import decision4

    info = plan.get("insight") or {}
    shadow = plan.get("candidate4") or {}
    used = info.get("source") in ("luna_low", "manual") and "usage" in info
    t = info.get("usage") or {}

    # Persist only the validated enums. No text, reasoning, file names or task hashes.
    def fields(key):
        import understanding

        if key not in shadow:
            return None
        labels = shadow[key]
        return json.dumps(
            {
                k: labels[k]
                for k in understanding.FIELDS
                if labels[k] in understanding.Q[k]["criteria"]
            }
        )

    db.execute(
        """INSERT INTO observation4(job,version,consultation,ms,input,cached,output,inferred,proposed,would_consult)
    VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            job,
            decision4.VERSION,
            2 if used and info.get("reused") else int(used),
            info.get("duration_ms"),
            t.get("inputTokens"),
            t.get("cachedInputTokens"),
            t.get("outputTokens"),
            fields("semantics"),
            fields("assignment"),
            shadow.get("consult"),
        ),
    )


def final_answer(t3, row):
    """Test delivery without retrieving a single message or child answer."""
    try:
        result = t3.execute(
            """SELECT count(*),coalesce(sum(i.status='completed'
            AND (json_type(i.payload_json,'$.streaming') IS NULL OR json_extract(i.payload_json,'$.streaming')=0)
            AND json_type(i.payload_json,'$.text')='text'
            AND length(trim(json_extract(i.payload_json,'$.text'),char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8232,8233,8239,8287,12288,65279)))>0
            AND json_extract(i.payload_json,'$.phase')='final_answer'),0),
            coalesce(sum(i.status='completed' AND json_extract(i.payload_json,'$.streaming')=0
            AND json_type(i.payload_json,'$.phase') IS NULL
            AND json_type(i.payload_json,'$.text')='text'
            AND length(trim(json_extract(i.payload_json,'$.text'),char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8232,8233,8239,8287,12288,65279)))>0),0)
            FROM orchestration_v2_projection_turn_items i
            JOIN orchestration_v2_projection_provider_turns p USING(thread_id,provider_thread_id,provider_turn_id)
            JOIN orchestration_v2_projection_run_attempts a ON p.run_attempt_id=a.attempt_id
               AND a.root_node_id=p.node_id AND i.run_id=a.run_id
            WHERE i.thread_id=? AND i.run_id=? AND i.type='assistant_message' AND i.parent_item_id IS NULL
              AND json_extract(p.payload_json,'$.nativeTurnRef.nativeId')=?""",
            (row["thread_id"], row["run_id"], row["tid"]),
        ).fetchone()
        return int(result[1] == 1 or result[0] == result[2] == 1)
    except sqlite3.Error:
        return None


def outcome(row):
    """Task quality and check execution have distinct evidence requirements."""
    if (
        row["quality"] == "failed"
        or row["status"] == "failed"
        or row["regression"]
        or "fail" in (row["tests"], row["review"])
    ):
        return "failed"
    if row["corrected"] or row["quality"] == "partial" or row["routing_error"]:
        return "partial"
    if row["status"] != "completed" or not row["measured"] or row["final_answer"] != 1:
        return "partial" if row["changed"] or row["final_answer"] else "unknown"
    if (
        row["quality"] == "accepted"
        and history.grade(row) == 1
        and row["state"] in ("checked", "unchanged")
        and (not row["writable"] or row["state"] == "checked")
    ):
        return "success"
    return "unknown"


def observations(db):
    yield from db.execute("""SELECT j.*,e.state,e.changed,r.routing_error,r.planned_roles,
        d.observed,d.completed,d.failed,a.final_answer,a.consultation,a.reassessments,a.package_counts,
        a.ms,a.input AS advisory_input,a.output AS advisory_output,a.cached AS advisory_cached
        FROM jobs j JOIN route_outcomes r ON j.id=r.job
        LEFT JOIN turn_evidence e ON j.id=e.job LEFT JOIN delegations d ON j.id=d.job
        LEFT JOIN observation4 a ON j.id=a.job WHERE j.origin='prompt' ORDER BY j.created DESC""")


def report(db):
    counts = Counter()
    groups = defaultdict(list)
    seen = set()
    for row in observations(db):
        result = outcome(row)
        counts[result] += 1
        counts["measured"] += bool(row["measured"])
        counts["planned"] += len(json.loads(row["planned_roles"] or "[]"))
        for k in ("observed", "completed", "failed"):
            if row[k] is not None:
                counts["agents_" + k] += row[k]
        if row["review"] == "pass" and row["state"] == "checked":
            counts["review_passes"] += 1
        if row["state"] == "checked":
            counts["checked"] += 1
        if row["final_answer"] == 0:
            counts["no_confirmed_answer"] += 1
        if row["consultation"] == 2:
            counts["opinion_cache_hits"] += 1
        if row["consultation"] == 1:
            counts["consultations"] += 1
            if row["advisory_input"] is not None and row["advisory_output"] is not None:
                counts["consultation_tokens"] += (
                    row["advisory_input"] + row["advisory_output"]
                )
        if (
            result == "unknown"
            or row["final_answer"] is None
            or row["reassessments"] is None
            or row["failed"] is None
            or row["completed"] is None
            or row["mode"] != "auto"
            or row["choice_reason"] == "override"
            or row["actual"] != row["selected"]
            or row["actual_effort"] != row["effort"]
            or row["consultation"] not in (0, 1)
            or not row["feedback"]
            or row["mixed"]
            or not row["actual"]
            or not row["actual_effort"]
            or not row["measured"]
            or row["observed"] is None
        ):
            continue
        key = row["thread"] or row["session"]
        if not key or key in seen:
            continue
        seen.add(key)
        band = tuple(
            row[k]
            for k in (
                "category",
                "language",
                "project",
                "complexity",
                "risk",
                "writable",
                "actual",
                "actual_effort",
                "observed",
                "consultation",
            )
        )
        first = (
            result == "success"
            and not row["retries"]
            and not row["provider_retries"]
            and row["reassessments"] == 0
            and not row["escalations"]
            and row["observed"]
            == row["completed"]
            == len(json.loads(row["planned_roles"] or "[]"))
            and not row["failed"]
            and not verification.check_summary(db, row["id"]).get("failed_attempts")
        )
        groups[band].append(
            (
                row["created"],
                int(first),
                row["elapsed"],
                (row["input"] + row["output"])
                if row["input"] is not None and row["output"] is not None
                else None,
            )
        )
    cohorts = []
    for band, rows in groups.items():
        if len(rows) < 30:
            continue
        _, ok, seconds, tokens = zip(*rows)
        cohorts.append(
            {
                "band": band,
                "n": len(rows),
                "first_pass": sum(ok),
                "interval99": history.wilson(sum(ok), len(rows)),
                "seconds": statistics.median(seconds) if None not in seconds else None,
                "tokens": statistics.median(tokens) if None not in tokens else None,
            }
        )
    return {
        "counts": counts,
        "eligible": sum(map(len, groups.values())),
        "cohorts": cohorts,
        "ranker": ranking4.proposals(groups),
        "policy": "shadow",
    }


if __name__ == "__main__":
    from contextlib import closing

    import discovery

    with closing(
        sqlite3.connect(
            (discovery.STATE / "history.sqlite").as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.row_factory = sqlite3.Row
        print(json.dumps(report(db), indent=2))
