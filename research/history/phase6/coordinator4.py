"""Reconcile a constrained execution graph against actual root and child receipts."""

import json
import sqlite3
import time
from contextlib import closing

import history
import journey
import orchestra
import outcomes6
import verification


def replay(graph, job, children, proof, answer, issue):
    """Observe only mechanically verifiable milestones. Never infer investigation quality."""
    s = orchestra.Scheduler(graph)
    rev = (proof or {}).get("revision")
    checks = bool(rev and proof["checks"] == "pass" and proof["state"] == "checked")
    root = job["session"]
    done = []
    for _ in range(len(s.nodes)):
        progress = False
        for p in s.ready():
            key = p["id"]
            actor = root
            if p["assignment"] == "native":
                matches = [x for x in children if x["role"] == p["owner"]]
                if len(matches) != 1:
                    continue
                receipt = matches[0]
                actor = receipt.get("actor")
                if (
                    not actor
                    or actor == root
                    or receipt["status"] != "completed"
                    or receipt["model"] != p["model"]
                    or receipt.get("effort") != p["effort"]
                ):
                    continue
                if p["kind"] == "review" and (not checks or proof["review"] != "pass"):
                    continue
                if key.endswith(":final") and p["kind"] != "review":
                    continue
            elif p["kind"] == "answer":
                if not answer or not proof or proof["state"] != "unchanged":
                    continue
            elif key == "lead:implementation":
                if not checks or not proof.get("changed"):
                    continue
            elif p["kind"] == "verification":
                if not checks or set(p["verify"]) - {"targeted tests", "diff"}:
                    continue
            else:
                # A broad receipt does not verify each component or research step.
                continue
            if not actor:
                continue
            token = s.start(key, actor)
            s.finish(
                key,
                token,
                evidence=history.digest(json.dumps([job["id"], key, actor, rev])),
                revision=rev,
            )
            done.append(key)
            progress = True
        if not progress:
            break
    return {
        "total": len(s.nodes),
        "receipts": len(done),
        "ready": len(s.ready()),
        "complete": bool(
            answer
            and job["status"] == "completed"
            and len(children)
            == sum(p["assignment"] == "native" for p in s.nodes.values())
            and s.complete(proof, rev, issue=issue)
        ),
        "replans": graph["revision"],
    }


def finish(db, t3, job, row, answer, catalog):
    if not journey.path().is_file():
        return
    with closing(
        sqlite3.connect(journey.path().as_uri() + "?mode=ro", uri=True, timeout=0.1)
    ) as log:
        plan = db.execute(
            "SELECT plan_id,planned_roles FROM route_outcomes WHERE job=?", (job["id"],)
        ).fetchone()
        if not plan:
            return
        record = log.execute(
            "SELECT graph FROM routes WHERE id=? AND job=? AND created>?",
            (plan[0], job["id"], time.time() - 7 * 86400),
        ).fetchone()
    if not record:
        return
    graph = json.loads(record[0])
    if graph.get("plan_id") != plan[0]:
        return
    from gui import children

    actors = children.observed(
        t3, row["thread_id"], row["tid"], catalog, identities=True
    )
    planned = outcomes6.roles(plan[1])
    if planned is None or len(planned) != len(actors):
        return
    stats = replay(
        graph,
        job,
        actors,
        verification.report(db, job["id"]),
        answer,
        verification.gate(db, job),
    )
    db.execute(
        "UPDATE observation4 SET package_counts=?,reassessments=? WHERE job=?",
        (json.dumps(stats), stats["replans"], job["id"]),
    )


def response(plan_id, job, db):
    row = db.execute(
        """SELECT a.final_answer,a.package_counts FROM observation4 a JOIN route_outcomes r ON a.job=r.job
        WHERE r.plan_id=? AND a.job=?""",
        (plan_id, job),
    ).fetchone()
    if not row:
        return ""
    parts = []
    if row[0] is not None:
        parts.append(
            "Final answer delivered" if row[0] else "Final answer not confirmed"
        )
    if row[1]:
        counts = json.loads(row[1])
        parts.append(f"{counts['receipts']}/{counts['total']} package receipts")
    return " · ".join(parts)
