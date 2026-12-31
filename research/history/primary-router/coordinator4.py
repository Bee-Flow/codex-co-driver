"""Reconcile a constrained execution graph against actual root and child receipts."""

import json
import sqlite3
import time
from contextlib import closing

import amend8
import history
import journey
import orchestra
import outcomes6
import static8
import verification


def replay(graph, job, children, proof, answer, issue, *, db=None, review=None):
    """Observe only mechanically verifiable milestones. Never infer investigation quality."""
    s = orchestra.Scheduler(graph)
    rev = (proof or {}).get("revision")
    checks = bool(rev and proof["checks"] == "pass" and proof["state"] == "checked")
    root = job["session"]
    done = []
    receipts = verification.host_receipts(db, job["id"], graph, rev)
    human_pending = static8.VISUAL in ((proof or {}).get("commands") or [])
    scope_checked = (
        checks
        and db
        and verification.has_table(db, "observations8")
        and db.execute(
            "SELECT 1 FROM observations8 WHERE job=? AND revision=? AND paths_ok=1 AND witnessed_violation=0",
            (job["id"], rev),
        ).fetchone()
    )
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
                    or sum(c.get("actor") == actor for c in children) != 1
                    or receipt["status"] != "completed"
                    or receipt["model"] != p["model"]
                    or receipt.get("effort") != p["effort"]
                ):
                    continue
                if p["kind"] == "review" and (
                    not checks
                    or proof["review"] != "pass"
                    or not review
                    or review.get("actor") != actor
                    or review.get("revision") != rev
                ):
                    continue
            elif p["kind"] == "answer":
                if not answer or not proof or proof["state"] != "unchanged":
                    continue
            elif p["kind"] == "verification":
                if not checks or "path scope" in p["verify"] and not scope_checked:
                    continue
            elif p["kind"] not in {
                "support",
                "discovery",
                "reassessment",
                "integration",
                "implementation",
            }:
                continue
            if (
                not actor
                or not rev
                or p["assignment"] == "isolated"
                or orchestra.host_required(p)
                and receipts.get(key) != actor
                or p["write"]
                and (
                    not proof["changed"]
                    or proof["state"] not in ("checked", "unverified")
                )
            ):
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
        "confirmed": done,
        "total": len(s.nodes),
        "receipts": len(done),
        "ready": len(s.ready()),
        "human_pending": human_pending,
        "complete": bool(
            not human_pending
            and answer
            and job["status"] == "completed"
            and len(children)
            == sum(p["assignment"] == "native" for p in s.nodes.values())
            and s.complete(proof, rev, issue=issue)
        ),
        "replans": graph["revision"],
        "verified_revision": rev if checks else None,
        "observed_revision": rev,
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
    proof = verification.report(db, job["id"])
    review = amend8.confirm(db, job, proof, actors)
    events = amend8.timeline(db, job["id"])
    required = bool(events and proof and events[-1]["revision"] == proof["revision"])
    extra = required and planned is not None and "reviewer" not in planned
    original = [
        a
        for a in actors
        if not (extra and review and a.get("actor") == review["actor"])
    ]
    stats = replay(
        graph,
        job,
        original,
        proof,
        answer,
        verification.gate(db, job),
        db=db,
        review=review,
    )
    if extra:
        stats["total"] += 1
        stats["replans"] += 1
        if review:
            stats["confirmed"].append("reviewer:final")
            stats["receipts"] += 1
        else:
            stats["ready"] += 1
    if review:
        stats["review8"] = review
    stats["unexpected"] = (
        planned is None
        or len(original) > len(planned)
        or any(a.get("role") not in planned for a in original)
    )
    if (
        stats["unexpected"]
        or (required or proof and proof["review"] == "pass")
        and not review
    ):
        stats["complete"] = False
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
        if counts.get("unexpected"):
            parts.append("Unplanned or unconfirmed helper")
    return " · ".join(parts)
