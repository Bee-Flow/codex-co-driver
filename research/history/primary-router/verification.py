"""Record only bounded local check evidence and reject unresolved contract or verification failures."""

import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import amend8
import discovery
import history
import registry

CHECKS = """
CREATE TABLE IF NOT EXISTS checks (
 job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 at REAL, attempt INTEGER, tool TEXT, identity TEXT, scheduler TEXT, code INTEGER, reused INTEGER,
 required INTEGER, seconds REAL, prior_seconds REAL, cpu_seconds REAL, max_rss_kib INTEGER, suite TEXT)
"""
TOOLS = {
    r["program"]: r["name"]
    for r in registry.CATALOG
    if r["program"] not in ("-", "go", "playwright", "pytest", "python")
}
TOOLS.update(
    {
        "bf-check": "bf-check",
        "bf-queue": "bf-queue",
        "pytest": "Pytest",
        "git": "git",
        "node": "node",
        "npm": "npm",
        "pnpm": "pnpm",
        "cargo": "cargo",
        "python": "python",
        "python3": "python",
        "go": "go",
        "just": "Just",
    }
)


def tool_name(command):
    name = Path(command[0]).name
    if name == "go" and len(command) > 1 and command[1] in ("test", "fix", "vet"):
        return "go " + command[1]
    if name in ("python", "python3") and command[1:3] == ["-m", "pytest"]:
        return "Pytest"
    return TOOLS.get(name, "local check")


def record(db, job_id, command, result, required, cwd, scope):
    job = history.get(db, job_id)
    if required and result["reused"]:
        raise RuntimeError("Mandatory verification cannot use cached results.")
    db.execute(CHECKS)
    label = tool_name(command)
    identity = history.digest(json.dumps([str(cwd.resolve()), scope, command]))
    db.execute(
        """INSERT INTO checks(job,at,attempt,tool,identity,scheduler,code,reused,required,seconds,prior_seconds,cpu_seconds,max_rss_kib)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            job_id,
            time.time(),
            job["retries"],
            label,
            identity,
            result["scheduler"],
            result["exit_code"],
            int(result["reused"]),
            int(required),
            result["elapsed"],
            result.get("previous_elapsed"),
            result.get("cpu_seconds"),
            result.get("max_rss_kib"),
        ),
    )
    # Keep every mandatory failure and its first successful rerun. Older
    # unresolved attempts remain outside the normal 128-row activity window.
    db.execute(
        _attempts(db)
        + """
        , protected AS (SELECT failure AS id FROM attempts WHERE recovery IS NOT NULL
            UNION SELECT recovery FROM attempts WHERE recovery IS NOT NULL
            UNION SELECT rowid FROM checks WHERE job=:job AND scheduler='gate7')
        DELETE FROM checks WHERE rowid IN (
            SELECT rowid FROM checks WHERE job=:job
              AND rowid NOT IN (SELECT failure FROM attempts WHERE recovery IS NULL)
            ORDER BY rowid IN (SELECT id FROM protected) DESC,rowid DESC LIMIT -1 OFFSET 128
        ) AND rowid NOT IN (SELECT id FROM protected)""",
        {"job": job_id},
    )
    names = set(json.loads(job["tools"] or "[]"))
    names.add(label)
    history.update(
        db,
        job_id,
        tools=json.dumps(sorted(names)),
        phase="verification",
        tests="fail"
        if result["exit_code"] or unresolved_checks(db, job_id)
        else "pass"
        if required
        else job["tests"],
    )


def has_table(db, name):
    return bool(
        db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (name,)
        ).fetchone()
    )


def launcher_retry(job, session):
    """The launcher stores the main checkout. The gate separately verifies the exact worktree."""
    path = discovery.STATE / "history.sqlite"
    if not job or not session or not path.is_file():
        return False
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        return (
            db.execute(
                """SELECT 1 FROM jobs WHERE id=? AND session=?
            AND origin='launcher' AND status='recovering' AND retries>0 AND turn IS NULL""",
                (job, history.digest(session)),
            ).fetchone()
            is not None
        )


def rule(session, turn_digest):
    """Look up only the exact root turn. A child turn id is never a root selector."""
    if not session or not turn_digest:
        return {}
    path = discovery.STATE / "history.sqlite"
    if not path.is_file():
        return {}
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.row_factory = sqlite3.Row
        if not has_table(db, "turn_evidence"):
            return {}
        row = db.execute(
            """SELECT e.scope,e.needs_review,e.solo,j.writable,j.id,j.retries,j.provider_retries FROM jobs j
            JOIN turn_evidence e ON j.id=e.job WHERE j.session=? AND j.turn=?""",
            (history.digest(session), turn_digest),
        ).fetchone()
        if not row:
            return {}
        result = dict(row)
        job = result.pop("id")
        result["attempt8c"] = (
            job,
            history.digest(session),
            turn_digest,
            result.pop("retries"),
            result.pop("provider_retries"),
        )
        import adapter8

        if proof := adapter8.gate_proof(db, job):
            result["bound8"] = proof
            result["admission8"] = amend8.policy(db, job)
        if (
            has_table(db, "review_exclusions")
            and db.execute(
                "SELECT 1 FROM review_exclusions WHERE job=?", (job,)
            ).fetchone()
        ):
            result["review_excluded"] = True
        return result


def scope_matches(session, turn_digest, root):
    """Only allow implicit impact scans for the exact unrestricted project turn."""
    path = discovery.STATE / "history.sqlite"
    if not session or not turn_digest or not path.is_file():
        return False
    try:
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)
        ) as db:
            return bool(
                db.execute(
                    """SELECT 1 FROM impact_scope5 s JOIN jobs j ON s.job=j.id
                  WHERE j.session=? AND j.turn=? AND j.writable=1 AND s.root=?""",
                    (
                        history.digest(session),
                        turn_digest,
                        history.digest(str(root.resolve())),
                    ),
                ).fetchone()
            )
    except sqlite3.Error:
        return False


def report(db, job_id):
    """Gate evidence is independent of test and review labels reported by an agent."""
    if not has_table(db, "turn_evidence"):
        return None
    row = db.execute(
        """SELECT scope, needs_review, peak_helpers, revision, changed, checks, review,
        commands, state, seconds, exit_code, checked_at FROM turn_evidence WHERE job=?""",
        (job_id,),
    ).fetchone()
    if not row:
        return None
    return dict(row) | {"commands": json.loads(row["commands"] or "[]")}


def record_gate(db, job, evidence, cwd):
    """A later revision supersedes all earlier hook results, including a clean review."""
    import gateorder8c

    if not gateorder8c.admit(db, job, evidence):
        return "ignored"
    if evidence.get("revision") is not None and not re.fullmatch(
        r"[a-f0-9]{24}", evidence["revision"]
    ):
        raise ValueError("Invalid check revision")
    fields = {
        key: evidence.get(key)
        for key in ("revision", "changed", "checks", "review", "seconds", "exit_code")
    }
    state = evidence.get("state", "unverified")
    previous = report(db, job["id"])
    if state == "checked" and (
        not fields["revision"]
        or not fields["changed"]
        or fields["checks"] != "pass"
        or fields["review"] not in ("na", "pass")
        or (previous and previous["needs_review"] and fields["review"] != "pass")
    ):
        state = "unverified"
    if state == "checked" and not compare_refactor(db, job["id"], cwd):
        state = "contracts"
    fields.update(
        state=state,
        commands=json.dumps(evidence.get("commands", [])),
        checked_at=time.time(),
        job=job["id"],
    )
    db.execute(
        """UPDATE turn_evidence SET revision=:revision,changed=:changed,checks=:checks,
        review=:review,commands=:commands,state=:state,seconds=:seconds,exit_code=:exit_code,
        checked_at=:checked_at WHERE job=:job""",
        fields,
    )
    import adapter8

    adapter8.witness(db, job["id"], evidence)
    amend8.record(db, job, evidence)
    # Only an in-process receipt from a fresh run, never a cached label.
    import static8

    receipt = evidence.get("receipt7")
    passed = fields["checks"] == "pass" and fields["exit_code"] == 0
    browser = bool(
        evidence.get("static8")
        and static8.valid(job["id"], evidence, db, failed=not passed)
    )
    tag = evidence.get("suite8")
    suite = static8.VERSION if browser else None
    if (
        type(tag) is tuple
        and len(tag) == 3
        and tag[0] == fields["revision"]
        and tag[1] in ("python", "go test", "project checks")
        and isinstance(tag[2], str)
        and re.fullmatch("[a-f0-9]{64}", tag[2])
    ):
        suite = tag[2]
        if not passed or tag[1] == "project checks" and receipt is None:
            receipt = tag[:2]
    if browser and not passed:
        receipt = (fields["revision"], static8.VERSION)
    failed = (
        fields["checks"] == "fail"
        and type(fields["exit_code"]) is int
        and fields["exit_code"] != 0
    )
    if (
        type(receipt) is tuple
        and len(receipt) == 2
        and receipt[0] == fields["revision"]
        and fields["revision"]
        and (
            receipt[1] == static8.VERSION
            if browser
            else (
                passed
                and receipt[1] in ("python", "go test")
                or suite
                and (failed or passed and receipt[1] == "project checks")
            )
        )
        and state in ("checked", "unverified")
        and type(fields["seconds"]) in (int, float)
        and fields["seconds"] >= 0
    ):
        db.execute(CHECKS)
        if not _has_suite(db):
            db.execute("ALTER TABLE checks ADD COLUMN suite TEXT")
        db.execute(
            """INSERT INTO checks(job,at,attempt,tool,identity,scheduler,code,reused,required,seconds,suite)
            VALUES(?,?,?,?,?, 'gate7',?,0,1,?,?)""",
            (
                job["id"],
                fields["checked_at"],
                job["retries"],
                receipt[1],
                fields["revision"],
                fields["exit_code"],
                fields["seconds"],
                suite,
            ),
        )
    updates = {}
    if (
        previous
        and previous["revision"]
        and (
            previous["revision"] != fields["revision"]
            or state in ("changed", "unexpected_edits")
        )
    ):
        updates.update(tests="unknown", review="unknown")
    if fields["checks"] in ("pass", "fail"):
        updates["tests"] = fields["checks"]
    if fields["review"] in ("pass", "missing"):
        updates["review"] = "pass" if fields["review"] == "pass" else "unknown"
    if (
        state == "unchanged"
        and not job["writable"]
        and job["category"]
        in ("review", "research", "discovery", "documentation", "refactor")
        and job["tests"] == "unknown"
    ):
        updates["tests"] = "na"
    if updates:
        history.update(db, job["id"], **updates)
    return state


def summary(db):
    """Keep automatic evidence separate from reported tests and explicit user ratings."""
    row = db.execute(
        """SELECT count(*) FILTER(WHERE state='checked') checked,
        count(*) FILTER(WHERE state='unchanged') unchanged,
        count(*) FILTER(WHERE state NOT IN ('checked','unchanged')) unverified,
        count(*) FILTER(WHERE state IS NULL) pending,
        count(*) FILTER(WHERE review='missing') missing_review,
        max(peak_helpers) peak_helpers FROM turn_evidence"""
    ).fetchone()
    return dict(row)


def check_summary(db, job_id=None):
    if not has_table(db, "checks"):
        return {"checks": 0, "reused": 0, "estimated_seconds_avoided": None}
    data = db.execute(
        """SELECT count(*) checks,coalesce(sum(reused),0) reused,
             sum(required) mandatory, sum(code!=0) failed_attempts,
             round(sum(seconds),3) elapsed, round(sum(cpu_seconds),3) cpu_seconds,
             max(max_rss_kib) peak_check_kib,
             round(sum(CASE WHEN reused=1 THEN prior_seconds-seconds END),3) estimated_seconds_avoided
             FROM checks WHERE ? IS NULL OR job=?""",
        (job_id, job_id),
    ).fetchone()
    return dict(data)


def _has_suite(db):
    return any(row[1] == "suite" for row in db.execute("PRAGMA table_info(checks)"))


def _attempts(db):
    # On a legacy read-only ledger there is no evidence for cross-revision recovery.
    same = "p.identity=c.identity"
    if _has_suite(db):
        same = "(CASE WHEN c.scheduler='gate7' AND c.suite IS NOT NULL THEN p.suite=c.suite ELSE p.identity=c.identity END)"
    return f"""WITH attempts AS (
        SELECT c.rowid failure,(SELECT min(p.rowid) FROM checks p
            WHERE p.job=c.job AND p.rowid>c.rowid AND {same}
            AND p.tool=c.tool AND p.scheduler IS c.scheduler AND p.at>=c.at
            AND p.required=1 AND p.reused=0 AND p.code=0) recovery
        FROM checks c WHERE c.job=:job AND c.code!=0 AND c.required=1)"""


def failure_counts(db, job_id):
    """Count mandatory failures and attempts still lacking a matching rerun."""
    if not has_table(db, "checks"):
        return (0, 0)
    return tuple(
        db.execute(
            _attempts(db)
            + " SELECT count(*),count(*) FILTER(WHERE recovery IS NULL) FROM attempts",
            {"job": job_id},
        ).fetchone()
    )


def unresolved_checks(db, job_id):
    return int(bool(failure_counts(db, job_id)[1]))


def contract_gap(db, job_id, proof):
    """Do not count test success as delivery of the wrong output in legacy KPIs."""
    import adapter8
    import contracts8

    try:
        bound = adapter8.gate_proof(db, job_id)
        if not bound:
            return False
        c = contracts8.Contract.decode(*bound)
        if c.local_action == "write" and not c.writable:
            return True
        if c.requested is None or c.requested != c.writable or not c.resolved:
            return True
        # The standalone advice command has no native turn or delivery projection.
        # Its manual finish status is not a verified outcome or a learning sample.
        if (
            not proof
            and c.permission_source == "hook"
            and db.execute(
                "SELECT 1 FROM jobs WHERE id=? AND origin='advice' AND turn IS NULL AND session IS NULL",
                (job_id,),
            ).fetchone()
        ):
            return False
        if not proof or c.write_scope in ("unresolved", "unspecified"):
            return True
        if (
            c.writable
            and not db.execute(
                """SELECT 1 FROM checks c JOIN jobs j ON j.id=c.job
            WHERE c.job=? AND c.scheduler='gate7' AND c.identity=? AND c.attempt=j.retries
            AND c.code=0 AND c.reused=0 AND c.required=1
            AND c.at BETWEEN j.created AND ?""",
                (job_id, proof["revision"], proof["checked_at"]),
            ).fetchone()
        ):
            return True
        snapshot = db.execute(
            "SELECT revision,changed,paths_ok,outputs FROM observations8 WHERE job=?",
            (job_id,),
        ).fetchone()
        return (
            not snapshot
            or snapshot[0] != proof["revision"]
            or snapshot[1] != proof["changed"]
            or bool(snapshot[1]) != c.writable
            or snapshot[2] != 1
            or bool(c.destinations and snapshot[3] != 1)
        )
    except (ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
        return True


def gate(db, job):
    """Check latest recorded mandatory runs. A reported pass cannot erase a measured failure."""
    if (
        has_table(db, "observations8")
        and db.execute(
            "SELECT 1 FROM observations8 WHERE job=? AND witnessed_violation=1",
            (job["id"],),
        ).fetchone()
    ):
        return "blocked"
    if has_table(db, "refactor_stages"):
        row = db.execute(
            "SELECT contracts_ok,after_metrics FROM refactor_stages WHERE job=?",
            (job["id"],),
        ).fetchone()
        if row and not row["contracts_ok"]:
            return "contracts"
        if row and not row["after_metrics"]:
            return "blocked"
    if has_table(db, "checks") and unresolved_checks(db, job["id"]):
        return "regression"
    proof = report(db, job["id"])
    if proof and proof["checks"] == "fail":
        return "regression"
    if proof and proof["review"] == "fail":
        return "finding"
    if contract_gap(db, job["id"], proof):
        return "blocked"
    if proof and proof["state"] is None and (job["session"] or proof["needs_review"]):
        return "blocked"
    if proof and proof["state"] not in (None, "checked", "unchanged"):
        return "blocked"
    if proof and proof["needs_review"] and proof["review"] != "pass":
        return "blocked"
    return None


def assessment(db, job, tests, review):
    """Require the same evidence for interactive, supervised and async delivery."""
    if review == "fail":
        return "finding"
    if tests == "fail":
        return "regression"
    issue = gate(db, job)
    if issue:
        return issue
    if history.lacks_evidence(job, tests, review):
        return "blocked"
    return None


def rating_fields(quality, corrected=False):
    if quality not in history.OUTCOMES or type(corrected) is not bool:
        raise ValueError("Invalid user rating")
    return {
        "quality": quality,
        "feedback": int(quality != "unknown"),
        "corrected": int(corrected and quality != "unknown"),
    }


def start_refactor(db, job_id, plan, cwd):
    if not plan["refactor"] or plan["read_only"]:
        return
    import refactor

    try:
        result = refactor.stage(db, job_id, cwd, "baseline", [])
    except (ValueError, OSError):
        plan["map_status"] = "manual"
        return
    plan["map_status"] = result["index_status"]
    plan["baseline"] = result["before"]
    history.update(db, job_id, phase="baseline")


def compare_refactor(db, job_id, cwd):
    if (
        not has_table(db, "refactor_stages")
        or not db.execute(
            "SELECT 1 FROM refactor_stages WHERE job=?", (job_id,)
        ).fetchone()
    ):
        return True
    import refactor

    try:
        comparison = refactor.stage(db, job_id, cwd, "compare", [])
    except (OSError, ValueError):
        return False
    return comparison["ok"]


def _host_binding(db, job, graph):
    """Exact root and attempt. This trusted host API is not a provider input."""
    import routeplan

    row = db.execute(
        """SELECT j.session,j.turn,j.workspace,j.retries,j.provider_retries,r.plan_id
        FROM jobs j JOIN route_outcomes r ON j.id=r.job WHERE j.id=?""",
        (job,),
    ).fetchone()
    if not row or not all(row[:3]) or row[5] != graph["plan_id"]:
        raise ValueError("Unbound package graph")
    return routeplan.fingerprint(["host-v1", job, list(row), graph])


def freeze_host(db, job, graph, expectations):
    """Host only, before work. Pin checker versions and expected observation digests.

    The host owns the labels and independently obtains observations. Never import
    checks or criteria from the project, a provider event or a generated plan.
    """
    import orchestra

    required = {p["id"] for p in graph["packages"] if orchestra.host_required(p)}
    if (
        not required
        or required != expectations.keys()
        or len(required) > 64
        or history.get(db, job)["phase"] != "intake"
        or (report(db, job) or {}).get("checked_at") is not None
        or any(
            type(pair) is not tuple
            or len(pair) != 2
            or not all(type(v) is str and re.fullmatch("[a-f0-9]{64}", v) for v in pair)
            for pair in expectations.values()
        )
    ):
        raise ValueError("Unbound or late acceptance criteria")
    binding = _host_binding(db, job, graph)
    db.execute("""CREATE TABLE IF NOT EXISTS host8c(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        binding TEXT NOT NULL, criteria TEXT NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS fixed8c BEFORE UPDATE ON host8c
                  BEGIN SELECT RAISE(ABORT,'Immutable package criteria'); END""")
    db.execute("""CREATE TABLE IF NOT EXISTS observations8c(
        job TEXT NOT NULL REFERENCES host8c(job) ON DELETE CASCADE, revision TEXT NOT NULL,
        package TEXT NOT NULL, actor TEXT NOT NULL, passed INTEGER NOT NULL,
        PRIMARY KEY(job, revision, package))""")
    db.execute(
        "INSERT INTO host8c VALUES(?,?,?)", (job, binding, json.dumps(expectations))
    )
    return binding


def host_result(
    db, job, graph, binding, revision, package, actor, checker, observation
):
    """Persist only scoped host comparisons. Conflicting duplicates invalidate a pass."""
    proof = report(db, job)
    if (
        not proof
        or proof["revision"] != revision
        or not revision
        or proof["state"] not in ("checked", "unchanged")
        or not isinstance(actor, str)
        or not re.fullmatch("[a-f0-9]{24}(?:[a-f0-9]{8})?", actor)
        or binding != _host_binding(db, job, graph)
    ):
        raise ValueError("Stale host result")
    row = db.execute(
        "SELECT criteria FROM host8c WHERE job=? AND binding=?", (job, binding)
    ).fetchone()
    if not row or not (expected := json.loads(row[0]).get(package)):
        raise ValueError("Unregistered package")
    passed = (
        type(checker) is str
        and type(observation) is str
        and expected == [checker, observation]
    )
    changed = db.execute(
        """INSERT INTO observations8c VALUES(?,?,?,?,?)
        ON CONFLICT(job,revision,package) DO UPDATE SET passed=0
        WHERE observations8c.passed AND (NOT excluded.passed OR observations8c.actor!=excluded.actor)""",
        (job, revision, package, actor, passed),
    )
    if changed.rowcount:
        # A late contradiction cannot leave a previous positive summary active.
        db.execute("UPDATE observation4 SET package_counts=NULL WHERE job=?", (job,))


def host_receipts(db, job, graph, revision):
    if not db or not revision or not has_table(db, "host8c"):
        return {}
    try:
        binding = _host_binding(db, job, graph)
    except ValueError:
        return {}
    return dict(
        db.execute(
            """SELECT package,actor FROM observations8c JOIN host8c USING(job)
        JOIN turn_evidence USING(job,revision)
        WHERE job=? AND binding=? AND revision=? AND passed=1""",
            (job, binding, revision),
        )
    )
