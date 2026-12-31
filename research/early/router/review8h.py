"""Private host API. Persist obligations, never permissions, prompts or answers."""

import hashlib
import re
from contextlib import contextmanager
from contextvars import ContextVar

_PRIOR: ContextVar[tuple[str, int] | None] = ContextVar("review_task", default=None)


@contextmanager
def resume(task, action):
    """Trusted coordinator supplies a prior task ID, never inferred from text."""
    token = _PRIOR.set((task, action))
    try:
        yield
    finally:
        _PRIOR.reset(token)


def binding():
    ref = _PRIOR.get()
    return list(ref) if ref else None


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS reviews8h(
    task TEXT, action INTEGER, workspace TEXT NOT NULL, session TEXT NOT NULL,
    subject TEXT NOT NULL, current_plan TEXT NOT NULL, state TEXT NOT NULL,
    revision TEXT, evidence TEXT, PRIMARY KEY(task,action))""")


def subject(plan, text, i):
    a = plan["actions8f"][i]
    begin, end = a["span"]
    clause = text[begin:end].strip(" .!?")
    clause = re.sub(
        r"\s+(?:only |pas )?(?:after (?:my )?(?:approval|consent)|na (?:mijn )?(?:akkoord|goedkeuring|toestemming)|now|nu)$",
        "",
        clause,
        flags=re.IGNORECASE,
    )
    return hashlib.sha256((a["goal"] + "\n" + clause).encode()).hexdigest()


def register(db, plan, text, workspace):
    """Called in the same transaction as the consent-checked route commit."""
    indices = plan.get("orchestration", {}).get("review_actions", [])
    link = plan.get("review_parent8h")
    if not indices and not link:
        return
    initialize(db)
    pid = plan["plan_id"]
    session = plan["session8c"] or ""
    if link:
        if (
            len(indices) != 1
            or plan["read_only"]
            or not plan["actions8f"][indices[0]]["permitted"]
        ):
            raise ValueError("A fresh authorized edit is required")
        cur = db.execute(
            """UPDATE reviews8h SET current_plan=?,state='open',revision=NULL,evidence=NULL
        WHERE task=? AND action=? AND workspace=? AND session=? AND subject=? AND state!='cancelled'""",
            (pid, *link, workspace, session, subject(plan, text, indices[0])),
        )
        if cur.rowcount != 1:
            raise ValueError("Task, session or action mismatch")
    else:
        for i in indices:
            db.execute(
                "INSERT INTO reviews8h VALUES(?,?,?,?,?,?,'open',NULL,NULL)",
                (pid, i, workspace, session, subject(plan, text, i), pid),
            )


def cancel(db, task, action):
    cur = db.execute(
        "UPDATE reviews8h SET state='cancelled',revision=NULL,evidence=NULL WHERE task=? AND action=? AND state='open'",
        (task, action),
    )
    if not cur.rowcount:
        raise ValueError("Inactive obligation")


def active(db, pid):
    initialize(db)
    return db.execute(
        "SELECT count(*) FROM reviews8h WHERE current_plan=? AND state='open'", (pid,)
    ).fetchone()[0]


def observe_revision(db, pid, revision):
    """Host supplies a measured revision, never a request field."""
    db.execute(
        """UPDATE reviews8h SET state='open',revision=?,evidence=NULL WHERE current_plan=?
    AND state!='cancelled' AND revision IS NOT ?""",
        (revision, pid, revision),
    )


def confirm(db, scheduler, gate, current):
    g = scheduler.graph
    pid = g["plan_id"]
    if not g.get("review_actions") or not g["require_review"] or not current:
        return False
    observe_revision(db, pid, current)
    reviewer = scheduler.nodes.get("reviewer:final") or {}
    if (
        not scheduler.complete(gate, current, issue=None)
        or not reviewer.get("evidence")
        or reviewer.get("checked_revision") != current
    ):
        return False
    if active(db, pid) != len(g["review_actions"]):
        return False
    changed = db.execute(
        """UPDATE reviews8h SET state='confirmed',evidence=?
    WHERE current_plan=? AND state='open' AND revision=?""",
        (reviewer["evidence"], pid, current),
    )
    return changed.rowcount == len(g["review_actions"])
