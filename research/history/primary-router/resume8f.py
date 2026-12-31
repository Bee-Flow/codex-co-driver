"""Launcher policy and evidence checkpoints. Never store an approval or prompt."""

import json

import capacity
import history
import routeplan
import routing

ORDER = ("low", "medium", "high", "xhigh")


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS launch_policy8f(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        project_id_hash TEXT NOT NULL, checkout TEXT NOT NULL,
        manual INTEGER NOT NULL CHECK(manual IN (0,1)),
        manual_role INTEGER NOT NULL CHECK(manual_role IN (0,1)),
        auto_escalate INTEGER NOT NULL CHECK(auto_escalate IN (0,1)),
        fresh_write INTEGER NOT NULL CHECK(fresh_write IN (0,1))
    )""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS fixed_launch_policy8f
        BEFORE UPDATE ON launch_policy8f BEGIN SELECT RAISE(ABORT,'Immutable policy'); END""")
    db.execute("""CREATE TABLE IF NOT EXISTS retry_context8f(
        job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL, issue TEXT NOT NULL, phase TEXT NOT NULL,
        tests TEXT NOT NULL, review TEXT NOT NULL,
        previous_evidence_digest TEXT, PRIMARY KEY(job,ordinal)
    )""")


def store(db, job, plan, root, project, auto_escalate, manual_role):
    manual = plan.get("choice_reason") == "override"
    if auto_escalate is None:
        auto_escalate = not manual
    if type(auto_escalate) is not bool or type(manual_role) is not bool:
        raise ValueError("Invalid launcher policy.")
    db.execute(
        "INSERT INTO launch_policy8f VALUES(?,?,?,?,?,?,?)",
        (
            job,
            history.digest(project),
            routeplan.checkout(root),
            manual,
            manual_role,
            auto_escalate,
            plan.get("version") == 2 and not plan["read_only"],
        ),
    )
    return auto_escalate


def restore(db, row):
    policy = db.execute(
        "SELECT * FROM launch_policy8f WHERE job=?", (row["id"],)
    ).fetchone()
    if not policy:
        raise RuntimeError("No saved launcher policy. Start a newly authorized plan.")
    row.update(
        {
            name: bool(policy[name])
            for name in ("manual", "manual_role", "auto_escalate", "fresh_write")
        }
    )
    row.update(project_id_hash=policy["project_id_hash"], checkout=policy["checkout"])
    stored = db.execute(
        """SELECT r.plan_id,c.challenge,c.seal
        FROM route_outcomes r LEFT JOIN contracts8 c ON c.job=r.job
        WHERE r.job=? AND r.version=2""",
        (row["id"],),
    ).fetchone()
    if stored or row["fresh_write"]:
        import contracts8

        if not stored or not stored["challenge"]:
            raise RuntimeError("Missing task scope. Start a newly authorized plan.")
        contract = contracts8.Contract.decode(stored["challenge"], stored["seal"])
        if (
            contract.identity != stored["plan_id"]
            or contract.writable != bool(row["writable"])
            or contract.writable != row["fresh_write"]
            or contract.writable
            and (
                contract.permission_source != "confirmed_plan"
                or not contract.resolved
                or contract.paths
                and contract.write_scope != "focused"
            )
        ):
            raise RuntimeError("Task scope or authorization changed.")


def report(db, job):
    policy = db.execute(
        "SELECT manual,manual_role,auto_escalate,fresh_write FROM launch_policy8f WHERE job=?",
        (job,),
    ).fetchone()
    if not policy:
        return None
    prior = db.execute(
        "SELECT ordinal,issue,phase,tests,review FROM retry_context8f WHERE job=? ORDER BY ordinal",
        (job,),
    )
    return {
        **{k: bool(v) for k, v in dict(policy).items()},
        "prior_attempts": [dict(r) for r in prior],
    }


def checkpoint(db, row, issue):
    previous = db.execute(
        "SELECT * FROM turn_evidence WHERE job=?", (row["id"],)
    ).fetchone()
    db.execute(
        "INSERT INTO retry_context8f VALUES(?,?,?,?,?,?,?)",
        (
            row["id"],
            row["retries"],
            issue,
            row["phase"],
            row["tests"],
            row["review"],
            history.digest(json.dumps(dict(previous), sort_keys=True))
            if previous
            else None,
        ),
    )


def recheck(row, root, project, allow_edits):
    if (
        not root
        or not project
        or history.digest(str(root.resolve())) != row["workspace"]
        or history.digest(project) != row["project_id_hash"]
        or routeplan.checkout(root) != row["checkout"]
    ):
        raise RuntimeError("Project or checkout changed. Review a new plan.")
    if row["writable"] and capacity.read_only_mount(root) is not False:
        raise RuntimeError("Write access is unavailable or unknown.")
    if row["fresh_write"] and allow_edits is not True:
        raise RuntimeError(
            "Review the unfinished scope and pass --allow-edits for this attempt."
        )


def supports(catalog, assignment):
    spec = catalog["models"].get(assignment["model"])
    return bool(
        spec
        and spec["t3"] in ("current", "legacy")
        and not spec["hidden"]
        and routing.family_of(assignment["model"]) != "luna"
        and assignment["effort"] in spec["efforts"]
    )


def replacement(job, catalog, strong):
    current = job["selected"]
    original = job["effort"]
    if not job.get("auto_escalate", not job.get("manual", False)):
        retained = {"model": current, "effort": original}
        return retained if supports(catalog, retained) else None
    # max/ultra/persistent have different semantics. Do not rank or substitute them.
    if original not in ORDER:
        return None
    family = routing.family_of(current)
    use_astra = strong or family in ("sol", "astra")
    target = "astra" if use_astra else "sol"
    effort = max(original, "high" if use_astra else "medium", key=ORDER.index)
    options = [
        name
        for name, spec in routing.candidates(catalog).items()
        if routing.family_of(name) == target and effort in spec["efforts"]
    ]
    if not options:
        return None
    return {"model": current if current in options else options[0], "effort": effort}
