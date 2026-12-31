"""Private, bounded observations. Execution is never a label for a guessed intent."""

import json
import sqlite3
import statistics
from collections import Counter, defaultdict

import history
import outcomes6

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
    used = info.get("source") in ("luna_low", "terra_low", "manual") and "usage" in info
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
            decision4.VERSION
            + "-checked7"
            + (
                "-terra"
                if info.get("advisor") == "gpt-6.1-terra"
                else "-luna"
                if used
                else "-local"
            ),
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
    if "planned_roles" in set(row.keys()):
        if outcomes6.blocks_delivery(row):
            return "partial"
        if outcomes6.agents(row) != "match" or not outcomes6.packages_confirmed(row):
            return "unknown"
    if (
        row["quality"] == "accepted"
        and history.grade(row) == 1
        and row["state"] in ("checked", "unchanged")
        and (not row["writable"] or row["state"] == "checked")
    ):
        return "success"
    return "unknown"


def observations(db, job=None, *, include_orphans=False):
    query = """SELECT j.*,e.state,e.changed,e.scope AS gate_scope,e.commands AS gate_commands,
        e.exit_code AS gate_exit,e.checked_at AS gate_at,r.routing_error,r.planned_roles,r.observed_roles,e.needs_review,e.revision AS revision_verified,e.checks AS gate_checks,e.review AS gate_review,
        d.observed,d.completed,d.failed,a.final_answer,a.consultation,a.reassessments,a.package_counts,
        a.version AS strategy_version,a.ms,a.input AS advisory_input,a.output AS advisory_output,a.cached AS advisory_cached
        FROM jobs j JOIN route_outcomes r ON j.id=r.job
        LEFT JOIN turn_evidence e ON j.id=e.job LEFT JOIN delegations d ON j.id=d.job
        LEFT JOIN observation4 a ON j.id=a.job WHERE j.origin='prompt'"""
    if include_orphans:
        query = query.replace(
            "FROM jobs j JOIN route_outcomes", "FROM jobs j LEFT JOIN route_outcomes"
        )
    if job is None:
        yield from db.execute(query + " ORDER BY j.created DESC,j.rowid DESC")
    else:
        yield from db.execute(query + " AND j.id=?", (job,))


def sample(db, row):
    """Use one eligibility test for the live policy and the shadow ranker."""
    if (
        row["consultation"] not in (0, 1)
        or not row["strategy_version"]
        or set(outcomes6.barriers(row)) - {"negative_evidence"}
        or outcomes6.gate_open(db, row)
    ):
        return None
    grade = history.grade(row)
    if grade is None:
        return None
    return int(
        grade
        and not row["routing_error"]
        and outcomes6.first_attempt(db, row, gate_checked=True)
    )


def report(db):
    """Read one snapshot of labels, graph proof and ledger. Never commit the caller's work."""
    if db.in_transaction:
        return _report(db)
    db.execute("BEGIN")
    try:
        return _report(db)
    finally:
        db.execute("ROLLBACK")


def _report(db):
    import cost7

    counts = Counter()
    groups = defaultdict(list)
    seen = set()

    observed = [
        dict(row, ledger7=cost7.read_job(db, row["id"]))
        for row in observations(db, include_orphans=True)
    ]
    for row in observed:
        result = outcome(row)
        if result == "success" and (
            set(outcomes6.barriers(row)) - {"manual_choice"}
            or outcomes6.gate_open(db, row)
        ):
            result = "unknown"
        counts[result] += 1
        counts["measured"] += bool(row["measured"])
        counts["planned"] += len(outcomes6.roles(row["planned_roles"]) or [])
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
            counts[
                "terra_low"
                if (row["strategy_version"] or "").endswith("-terra")
                else "luna_low"
            ] += 1
            if row["advisory_input"] is not None and row["advisory_output"] is not None:
                counts["consultation_tokens"] += (
                    row["advisory_input"] + row["advisory_output"]
                )
        first = sample(db, row)
        if first is None:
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
        if row["consultation"] and (row["strategy_version"] or "").endswith("-terra"):
            band = (*band[:-1], 3)
        groups[band].append(
            (
                row["created"],
                first,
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
    import adapter8

    objective = outcomes6.audit(db, observed)
    shadow = objective["shadow7"]
    return {
        "counts": counts,
        "eligible": sum(map(len, groups.values())),
        "cohorts": cohorts,
        "ranker": {"version": shadow["version"], "shadow": shadow["proposals"]},
        "cost7": cost7.report(db),
        "phase8a": adapter8.report(db, observed),
        "policy": "shadow",
        "objective": objective,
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
