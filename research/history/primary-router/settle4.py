"""Reconcile one confirmed root turn after T3 projects its terminal event."""

import sqlite3
import threading
import time
from contextlib import closing

import discovery
import history
import telemetry


def settle(session, turn, plan_id, *, allow_missing=True):
    if not session or not turn or not plan_id:
        return False
    path = discovery.STATE / "history.sqlite"
    if not path.is_file():
        return False
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.15)
    ) as db:
        db.row_factory = sqlite3.Row
        q = """SELECT j.* FROM jobs j JOIN route_outcomes r ON j.id=r.job
             WHERE r.plan_id=? AND j.session=? AND j.turn=? AND j.origin='prompt'"""
        params = (plan_id, history.digest(session), history.digest(turn))
        job = db.execute(q, params).fetchone()
        if job is None:
            return False
        with telemetry.projections() as t3:
            rows = t3.execute(
                telemetry.QUERY.replace(
                    "ORDER BY p.started_at",
                    """AND json_extract(pt.payload_json,'$.nativeThreadRef.nativeId')=?
             AND json_extract(p.payload_json,'$.nativeTurnRef.nativeId')=?""",
                ),
                (telemetry.since(job["created"] - 120), session, turn),
            ).fetchall()
            row = telemetry.prompt_turn(rows)
            if job["measured"]:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    _, delivered = telemetry.refresh_prompt(
                        db, t3, job, row, discovery.catalog(offline=True)
                    )
                return allow_missing or delivered == 1
            if row is None:
                return False
            if (
                row["state"] not in telemetry.TERMINAL
                or row["run_status"] not in telemetry.TERMINAL
                or row["state"] != row["run_status"]
            ):
                return False
            if not allow_missing and row["state"] == "completed":
                import evidence4

                if evidence4.final_answer(t3, row) != 1:
                    return False
            catalog = discovery.catalog(offline=True)
            with db:
                db.execute("BEGIN IMMEDIATE")
                job = db.execute(q, params).fetchone()
                if not job or job["measured"]:
                    return bool(job)
                if job["thread"] and job["thread"] != history.digest(row["thread_id"]):
                    return False
                return telemetry.finalize_prompt(db, t3, job, row, catalog)


def schedule(session, turn, plan_id):
    # No RPCs and no permanent polling. The next sync can recover after a shutdown.
    def worker():
        for delay in (0.35, 1, 3):
            time.sleep(delay)
            try:
                if settle(session, turn, plan_id, allow_missing=delay == 3):
                    return
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
                continue

    threading.Thread(target=worker, daemon=True, name="t3-receipt").start()
