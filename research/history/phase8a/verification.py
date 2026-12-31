"""Record only bounded local check evidence and reject unresolved contract or verification failures."""

import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import discovery
import history
import registry

CHECKS = """
CREATE TABLE IF NOT EXISTS checks (
 job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 at REAL, attempt INTEGER, tool TEXT, identity TEXT, scheduler TEXT, code INTEGER, reused INTEGER,
 required INTEGER, seconds REAL, prior_seconds REAL, cpu_seconds REAL, max_rss_kib INTEGER)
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
    db.execute(
        """DELETE FROM checks WHERE rowid IN (
             SELECT rowid FROM checks WHERE job=? ORDER BY rowid DESC LIMIT -1 OFFSET 128
           ) AND (required=0 OR code=0 OR rowid NOT IN (
             SELECT max(rowid) FROM checks WHERE job=? AND required=1 GROUP BY identity
           ))""",
        (job_id, job_id),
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
            """SELECT e.scope,e.needs_review,e.solo,j.writable,j.id FROM jobs j
            JOIN turn_evidence e ON j.id=e.job WHERE j.session=? AND j.turn=?""",
            (history.digest(session), turn_digest),
        ).fetchone()
        if not row:
            return {}
        result = dict(row)
        job = result.pop("id")
        import adapter8

        if proof := adapter8.gate_proof(db, job):
            result["bound8"] = proof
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
    # Only an in-process receipt from a fresh run, never a cached label.
    receipt = evidence.get("receipt7")
    if (
        type(receipt) is tuple
        and len(receipt) == 2
        and receipt[0] == fields["revision"]
        and fields["revision"]
        and receipt[1] in ("python", "go test")
        and fields["checks"] == "pass"
        and fields["exit_code"] == 0
        and state in ("checked", "unverified")
        and type(fields["seconds"]) in (int, float)
        and fields["seconds"] >= 0
    ):
        db.execute(CHECKS)
        db.execute(
            """INSERT INTO checks(job,at,attempt,tool,identity,scheduler,code,reused,required,seconds)
            SELECT ?,?,?,?,?, 'gate7',0,0,1,? WHERE NOT EXISTS (
            SELECT 1 FROM checks WHERE job=? AND scheduler='gate7' AND identity=? AND tool=?)""",
            (
                job["id"],
                fields["checked_at"],
                job["retries"],
                receipt[1],
                fields["revision"],
                fields["seconds"],
                job["id"],
                fields["revision"],
                receipt[1],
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


def unresolved_checks(db, job_id):
    return db.execute(
        """SELECT EXISTS(SELECT 1 FROM checks c WHERE job=? AND required=1 AND code!=0
             AND NOT EXISTS (SELECT 1 FROM checks p WHERE p.job=c.job AND p.identity=c.identity AND p.rowid>c.rowid
                               AND p.required=1 AND p.reused=0 AND p.code=0))""",
        (job_id,),
    ).fetchone()[0]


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
