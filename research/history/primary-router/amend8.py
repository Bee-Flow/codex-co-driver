"""Append-only per-root review obligations. No messages, file paths or native IDs."""

import sqlite3
import time
import tomllib

import discovery


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS review8(
        seq INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        at REAL NOT NULL, session TEXT, turn TEXT, revision TEXT NOT NULL, status TEXT NOT NULL,
        reason TEXT NOT NULL, model TEXT, effort TEXT, blocker TEXT, actor TEXT, child_turn TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS review8_job ON review8(job,seq)")
    db.execute("""CREATE TRIGGER IF NOT EXISTS fixed_review8 BEFORE UPDATE ON review8
        BEGIN SELECT RAISE(ABORT,'Immutable review event'); END""")
    db.execute("""CREATE TABLE IF NOT EXISTS admission8(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE, blocker TEXT)""")


def register(db, job, plan):
    blocker = None
    if (
        plan.get("sampled")
        or plan.get("conflict")
        or plan.get("solo")
        or plan["team"].get("solo")
    ):
        blocker = "Delegation restricted"
    elif (
        plan.get("budget_low")
        or plan["mode"] == "eco"
        or plan.get("limited")
        and plan["parallelism"] < 2
    ):
        blocker = "Insufficient capacity or budget"
    elif (
        plan.get("requested_helpers")
        and len(plan["team"]["steps"]) >= plan["requested_helpers"]
        and not any(s["native"] == "reviewer" for s in plan["team"]["steps"])
    ):
        blocker = "Requested helper limit reached"
    db.execute("INSERT INTO admission8 VALUES(?,?)", (job, blocker))


def policy(db, job):
    import routeplan

    row = db.execute(
        """SELECT a.blocker,j.mode,j.selected FROM admission8 a JOIN jobs j ON a.job=j.id WHERE a.job=?""",
        (job,),
    ).fetchone()
    if not row:
        return {"blocker": "Review admission unavailable"}
    pending, active = routeplan.reserved(db)
    return dict(row, reserved=pending + active)


def assignment(policy, root):
    """Check current eligibility separately from the original planned concurrency."""
    if policy.get("solo"):
        return None, None, "Solo"
    if policy.get("review_excluded"):
        return None, None, "Reviewer excluded"
    if not policy.get("bound8"):
        # Pre-contract checks still use the installed native role.
        spec = tomllib.loads(
            (discovery.LAUNCHER.parent / "roles/reviewer.toml").read_text()
        )
        return spec["model"], spec["model_reasoning_effort"], None
    import capacity
    import teams
    import telemetry

    a = policy.get("admission8", {})
    if a.get("blocker"):
        return None, None, a["blocker"]
    catalog = discovery.catalog(offline=True)
    spec = teams.roles(catalog).get("reviewer")
    if (
        not spec
        or catalog["models"].get(a.get("selected"), {}).get("multi_agent") != "v2"
    ):
        return None, None, "Native review unavailable"
    host = dict(capacity.resources(root))
    low = any(w["remaining_percent"] <= 10 for w in discovery.quota(offline=True))
    try:
        active = telemetry.workload()
    except (OSError, sqlite3.Error):
        active = None
    if (
        active is None
        or max(active, a["reserved"]) >= 4
        or capacity.width(host, 2, True, a["mode"], low) < 2
    ):
        return None, None, "Insufficient capacity or budget"
    return spec["model"], spec["effort"], None


def append(
    db,
    job,
    revision,
    status,
    reason,
    model,
    effort,
    *,
    blocker=None,
    actor=None,
    child_turn=None,
):
    db.execute(
        """INSERT INTO review8(job,at,session,turn,revision,status,reason,model,effort,blocker,actor,child_turn)
        SELECT id,?,session,turn,?,?,?,?,?,?,?,? FROM jobs WHERE id=?""",
        (
            time.time(),
            revision,
            status,
            reason,
            model,
            effort,
            blocker,
            actor,
            child_turn,
            job,
        ),
    )


def timeline(db, job):
    import verification

    if not verification.has_table(db, "review8"):
        return []
    return [
        dict(r)
        for r in db.execute(
            """SELECT a.*, 'reviewer' role,'gate' source,'independent review' responsibility
        FROM review8 a JOIN jobs j ON a.job=j.id AND a.session=j.session AND a.turn=j.turn
        WHERE a.job=? ORDER BY seq""",
            (job,),
        )
    ]


def record(db, job, e):
    raw = e.get("amend8")
    if type(raw) is not tuple or len(raw) != 9:
        return
    session, turn, rev, reason, model, effort, blocker, actor, child = raw
    if (
        not rev
        or (session, turn, rev) != (job["session"], job["turn"], e.get("revision"))
        or not job["writable"]
    ):
        return
    log = timeline(db, job["id"])
    prev = log[-1] if log and log[-1]["revision"] == rev else {}
    args = (reason, model, effort)
    if blocker:
        if blocker != prev.get("blocker"):
            append(db, job["id"], rev, "blocked", *args, blocker=blocker)
    elif (
        not prev
        or prev["status"] == "blocked"
        or prev["status"] in ("confirmed", "observed")
        and e.get("review") != "pass"
        or (prev["model"], prev["effort"]) != (model, effort)
    ):
        append(db, job["id"], rev, "requested", *args)
    elif (
        (
            prev["status"] == "requested"
            or (prev["actor"], prev["child_turn"]) != (actor, child)
        )
        and actor
        and actor != session
        and child
        and child != turn
        and e.get("review") == "pass"
    ):
        append(db, job["id"], rev, "observed", *args, actor=actor, child_turn=child)


def matches(event, actors):
    """Match the recorded transcript actor to exactly one direct child."""
    actor = event.get("actor")
    if not actor or actor == event.get("session"):
        return False
    children = [a for a in actors if a.get("actor") == actor]
    return (
        len(children) == 1
        and children[0].get("status") == "completed"
        and all(
            event.get(k) and children[0].get(k) == event[k]
            for k in ("role", "model", "effort")
        )
    )


def confirm(db, job, proof, actors):
    """Require agreement of transcript and direct T3/Codex spawn edge."""
    log = timeline(db, job["id"])
    if not log or not proof or proof["review"] != "pass":
        return None
    r = log[-1]
    if r["revision"] != proof["revision"] or r["status"] not in (
        "observed",
        "confirmed",
    ):
        return None
    linked = matches(r, actors)
    status = "confirmed" if linked else "observed"
    if r["status"] != status:
        append(
            db,
            job["id"],
            r["revision"],
            status,
            r["reason"],
            r["model"],
            r["effort"],
            actor=r["actor"],
            child_turn=r["child_turn"],
            blocker=None if linked else "Native child confirmation withdrawn",
        )
    if not linked:
        return None
    return {k: r[k] for k in ("revision", "actor", "model", "effort")}
