"""One rolling, content-free work graph per started route. Observations never issue RPCs."""

import json
import re
import sqlite3
import time
from contextlib import closing

import discovery
import history
import orchestra

SIGNALS = {
    "turn_failed": "stalled",
    "repeated_failures": "stalled",
    "context_pressure": "scope",
    "verification_blocked": "regression",
    "failed": "stalled",
    "inefficient": "stalled",
    "complexity": "contracts",
    "interrupted": "stalled",
    **{k: k for k in (*orchestra.RECOVERY, *orchestra.STOP)},
}


def path():
    return discovery.STATE / "journey.sqlite"


def start(plan, job):
    graph = plan.get("orchestration")
    if (
        not graph
        or graph["plan_id"] != plan["plan_id"]
        or not re.fullmatch("[a-f0-9]{32}", plan["plan_id"])
    ):
        return
    now = int(time.time())
    with closing(sqlite3.connect(path(), timeout=0.15)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS routes(
        id TEXT PRIMARY KEY, job TEXT NOT NULL, created INTEGER NOT NULL,
        graph TEXT NOT NULL, seen TEXT NOT NULL DEFAULT '[]')""")
        columns = {r[1] for r in db.execute("PRAGMA table_info(routes)")}
        if "proposed" not in columns:
            db.execute("ALTER TABLE routes ADD COLUMN proposed TEXT")
        if "attempts" not in columns:
            db.execute(
                "ALTER TABLE routes ADD COLUMN attempts TEXT NOT NULL DEFAULT '[]'"
            )
        db.execute("DELETE FROM routes WHERE created<?", (now - 7 * 86400,))
        db.execute(
            "INSERT OR IGNORE INTO routes(id,job,created,graph) VALUES(?,?,?,?)",
            (graph["plan_id"], job, now, json.dumps(graph)),
        )
        db.execute(
            "DELETE FROM routes WHERE rowid IN (SELECT rowid FROM routes ORDER BY rowid DESC LIMIT -1 OFFSET 512)"
        )


def signal(plan_id, event):
    if event not in SIGNALS or not path().is_file():
        return
    with (
        closing(
            sqlite3.connect(path().as_uri() + "?mode=rw", uri=True, timeout=0.08)
        ) as db,
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT coalesce(proposed,graph),seen FROM routes WHERE id=? AND created>?",
            (plan_id, time.time() - 86400),
        ).fetchone()
        if not row:
            return
        seen = json.loads(row[1])
        if event in seen:
            return
        graph = orchestra.Scheduler(json.loads(row[0])).replan(SIGNALS[event])
        # These proposals have no authority or execution receipts. Keep their order
        # and timestamps apart from the immutable, originally dispatched plan.
        lead = next(p for p in graph["packages"] if p["owner"] == "lead")
        graph.setdefault("proposals", []).append(
            {
                "at": time.time(),
                "reason": event,
                "source": "progress",
                "role": lead["owner"],
                "responsibility": "reassessment",
                "model": lead.get("model"),
                "effort": lead.get("effort"),
                "status": "blocked" if graph["blockers"] else "proposed",
            }
        )
        db.execute(
            "UPDATE routes SET proposed=?,seen=? WHERE id=?",
            (json.dumps(graph), json.dumps(seen + [event]), plan_id),
        )
        return graph


def command(plan_id, thread, turn, item):
    """Retain content-free provider observations separately from mandatory checks."""
    if not path().is_file():
        return
    failed = item.get("status") == "failed"
    if not failed and not (
        item.get("status") == "completed"
        and type(item.get("exitCode")) is int
        and item["exitCode"] == 0
    ):
        return
    key = [thread, turn, item.get("cwd"), item.get("command")]
    check = None
    if all(isinstance(s, str) and s.strip() for s in key):
        check = history.digest(json.dumps(key))
    if not failed and not check:
        return
    event = history.digest(json.dumps([thread, turn, item["id"]]))
    with (
        closing(
            sqlite3.connect(path().as_uri() + "?mode=rw", uri=True, timeout=0.08)
        ) as db,
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT attempts FROM routes WHERE id=? AND created>?",
            (plan_id, time.time() - 86400),
        ).fetchone()
        if not row:
            return
        attempts = json.loads(row[0])
        if len(attempts) >= 512 or any(a["event"] == event for a in attempts):
            return
        attempts.append(
            {"at": time.time(), "event": event, "check": check, "failed": failed}
        )
        db.execute(
            "UPDATE routes SET attempts=? WHERE id=?", (json.dumps(attempts), plan_id)
        )


def _summary(attempts):
    # A pass can only close earlier failures with a known, identical check key.
    passed = set()
    failed = recovered = 0
    for attempt in reversed(attempts):
        key = attempt["check"]
        if attempt["failed"]:
            failed += 1
            recovered += int(key in passed)
        elif key:
            passed.add(key)
    return _label(failed, failed - recovered)


def _label(failed, unresolved):
    if not failed:
        return None
    noun = "attempt" if failed == 1 else "attempts"
    return f"{failed} failed {noun} · {failed - unresolved} recovered · {unresolved} unresolved"


def required_checks(db, job):
    import verification

    return _label(*verification.failure_counts(db, job))


def receipt(plan_id, job, observed, state, proof):
    if not path().is_file():
        return
    from advisory import packages

    with closing(
        sqlite3.connect(path().as_uri() + "?mode=ro", uri=True, timeout=0.1)
    ) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(
            "SELECT * FROM routes WHERE id=? AND job=? AND created>?",
            (plan_id, job, time.time() - 7 * 86400),
        ).fetchone()
    if not row:
        return
    record = dict(row)
    graph = json.loads(record["graph"])
    proposed = json.loads(record.get("proposed") or record["graph"])
    seen = json.loads(record["seen"])
    attempts = _summary(json.loads(record.get("attempts", "[]")))
    statuses = [x["status"] for x in observed]
    checks = (proof or {}).get("state") or "Awaiting evidence"
    notes = [s.replace("_", " ") for s in seen]
    if proposed["blockers"]:
        replan = "Blocked · " + ", ".join(proposed["blockers"])
    else:
        replan = ("Proposed for next turn · " + ", ".join(notes)) if notes else "None"
    return {
        # Legacy modified plans have no trustworthy original package list.
        "packages": packages(graph) if not graph.get("signals") else [],
        "proposals": proposed.get("proposals", []),
        "progress": f"{state} · {len(observed)} observed helpers · {statuses.count('completed')} completed",
        "attempts": attempts,
        "verification": checks,
        "replan": replan,
    }


def next_step(job, verified):
    """Only reuse a finite issue code for the exact prior job. No old scope or permissions."""
    if verified or not path().is_file():
        return None
    try:
        with closing(
            sqlite3.connect(path().as_uri() + "?mode=ro", uri=True, timeout=0.1)
        ) as db:
            row = db.execute(
                "SELECT coalesce(proposed,graph) FROM routes WHERE job=? AND created>? ORDER BY rowid DESC LIMIT 1",
                (job, time.time() - 86400),
            ).fetchone()
        if row:
            graph = json.loads(row[0])
            if set(graph["blockers"]) - {"missing independent review"}:
                return "blocked"
            if graph["signals"] and graph["signals"][-1] in orchestra.RECOVERY:
                return graph["signals"][-1]
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        return None
    return None


def brief(code):
    if code == "blocked":
        return "Reassess the blocker first. Never replay a previous task automatically."
    if code in orchestra.RECOVERY:
        return orchestra.SUPPORT[orchestra.RECOVERY[code]][1]
    return ""


def followup(plan, context):
    if not context or not plan.get("followup"):
        return
    code = context.get("reassessment")
    if code not in orchestra.RECOVERY:
        return
    # Fresh authority, resources and owners apply. Reopen only an evidence step.
    graph = orchestra.Scheduler(plan["orchestration"]).replan(code)
    graph["continuation"] = code
    graph["revision"] = 0
    graph["signals"] = []
    for p in graph["packages"]:
        p["id"] = "lead:followup" if p["id"] == "reassess:1" else p["id"]
        p["needs"] = ["lead:followup" if k == "reassess:1" else k for k in p["needs"]]
    plan["orchestration"] = graph
