"""T3 commitments, latest revision observations and conservative shadow outcomes."""

import json
import re
import sqlite3
from collections import Counter
from dataclasses import replace

import amend8
import contracts8 as core
import outcomes6
import verification


def initialize(db):
    amend8.initialize(db)
    db.execute("""CREATE TABLE IF NOT EXISTS contracts8(
    job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    plan TEXT NOT NULL UNIQUE, challenge TEXT NOT NULL, seal TEXT NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS fixed_contract8 BEFORE UPDATE ON contracts8
          BEGIN SELECT RAISE(ABORT,'Immutable contract'); END""")
    db.execute("""CREATE TABLE IF NOT EXISTS observations8(
    job TEXT PRIMARY KEY REFERENCES contracts8(job) ON DELETE CASCADE,
    revision TEXT NOT NULL, changed INTEGER NOT NULL, paths_ok INTEGER,
    witnessed_violation INTEGER NOT NULL, test_changed INTEGER, head_changed INTEGER,
    checks_seconds REAL,outputs INTEGER)""")


_INPUT = re.compile(
    r"\b(?:read|inspect|compare|from|lees|inspecteer|vergelijk|vanuit)\s+(?:(?:the|het|de|file|bestand)\s+){0,2}$",
    re.IGNORECASE,
)


def commit(plan, text, *, confirmed):
    import policy

    # A named artifact is necessary but never sufficient for success. This adds
    # no permission. A false positive only withholds learning credit.
    if not plan["read_only"]:
        seen = policy._QUOTED.sub(
            lambda m: (
                m[0][1:-1]
                if policy._PATH.fullmatch(m[0][1:-1])
                and not (
                    m.string[: m.start()].rstrip().endswith((".", "!", "?"))
                    and not m.string[m.end() :].strip(" .!?")
                )
                else " "
            ),
            policy._BLOCK.sub(" ", text),
        )
        _, excluded = policy._paths(seen)
        excluded = [x.removeprefix("./") for x in excluded]
        names = set()
        for m in policy._PATH.finditer(seen):
            # A leading path can itself be the requested target. Drop only
            # explicit inputs followed by an edit of another named artifact.
            before, after = seen[: m.start()], seen[m.end() :]
            edit = policy._EDIT.search(after.casefold())
            if (
                _INPUT.search(before)
                and edit
                and policy._PATH.search(after, edit.end())
                and not policy._EDIT.search(before.casefold())
            ):
                continue
            names.add(m[0].removeprefix("./").rstrip("."))
        plan["destinations8"] = [
            core.digest(plan["plan_id"] + "\0" + name)
            for name in sorted(names)
            if core.safe(name)
            and not name.replace(".", "").isdecimal()
            and not any(
                name == x or name.startswith(x.rstrip("/") + "/") for x in excluded
            )
        ][:64]
    c = core.freeze(plan, text, confirmed=confirmed)
    plan["challenge8"] = [c.encode(), c.seal]


def register(db, job, plan):
    if "challenge8" not in plan:
        return
    c = core.Contract.decode(*plan["challenge8"])
    if (
        c.method != "t3"
        or replace(
            core.freeze(plan, "", confirmed=c.permission_source == "confirmed_plan"),
            goal_digest=c.goal_digest,
        )
        != c
        or c.identity != plan["plan_id"]
        or c.writable == plan["read_only"]
    ):
        raise ValueError("Invalid challenge binding")
    amend8.register(db, job, plan)
    db.execute(
        "INSERT INTO contracts8 VALUES(?,?,?,?)", (job, c.identity, c.encode(), c.seal)
    )


def gate_proof(db, job):
    if not verification.has_table(db, "contracts8"):
        return None
    r = db.execute(
        "SELECT challenge,seal FROM contracts8 WHERE job=?", (job,)
    ).fetchone()
    return tuple(r) if r else None


def inspect_delta(policy, paths, committed, *, root=None):
    c = core.Contract.decode(*policy["bound8"])
    ok = c.check_paths(paths)
    if "commit" in c.limits and committed:
        ok = False

    def test_asset(path):
        name = path.split("/")[-1].lower()
        return (
            name.startswith("test_")
            or name.endswith(("_test.go", "_test.py"))
            or ".test." in name
            or ".spec." in name
            or bool(set(path.split("/")[:-1]) & {"tests", "__tests__", "test"})
        )

    changed = {
        core.digest(c.identity + "\0" + p)
        for p in paths
        if root is None
        or (
            core.safe(p)
            and (root / p).is_file()
            and not (root / p).is_symlink()
            and (root / p).resolve().is_relative_to(root.resolve())
        )
    }
    return (
        c.seal,
        ok,
        any(map(test_asset, paths)),
        committed,
        changed.issuperset(c.destinations),
    )


def witness(db, job, e):
    raw = e.get("delta8")
    fields = gate_proof(db, job)
    if (
        type(raw) is not tuple
        or not fields
        or len(raw) != 5
        or raw[0] != fields[1]
        or not e.get("revision")
    ):
        return
    _, ok, changed, head, outputs = raw
    db.execute(
        """INSERT INTO observations8 VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(job) DO UPDATE SET revision=excluded.revision,changed=excluded.changed,
        paths_ok=excluded.paths_ok,witnessed_violation=max(witnessed_violation,excluded.witnessed_violation),
        test_changed=excluded.test_changed,head_changed=excluded.head_changed,checks_seconds=excluded.checks_seconds,outputs=excluded.outputs""",
        (
            job,
            e["revision"],
            e["changed"],
            ok,
            ok is False,
            changed,
            head,
            e.get("seconds"),
            outputs,
        ),
    )


def assess(db, r, c, s):
    current = bool(
        s and s["revision"] == r["revision_verified"] and s["changed"] == r["changed"]
    )
    violation = bool(s and s["witnessed_violation"]) or r["state"] == "unexpected_edits"
    checked = current and r["state"] == ("checked" if r["changed"] else "unchanged")
    bound = bool(
        r["turn"]
        and r["session"]
        and r["thread"]
        and r["measured"]
        and r["mixed"] == 0
        and r["actual"] == r["selected"]
        and r["actual_effort"] == r["effort"]
        and r["actual"]
        and r["actual_effort"]
    )
    packages = outcomes6.packages_confirmed(r)
    agents = outcomes6.agents(r) == "match" and outcomes6.roles(
        r["planned_roles"]
    ) == list(c.roles)
    actual = json.loads(r["observed_roles"] or "[]")
    violation |= bool(
        ("solo" in c.limits and r["observed"])
        or any(agent.get("role") in c.forbidden for agent in actual)
    )
    passed = None
    if r["tests"] == "fail" or r["gate_checks"] == "fail":
        passed = False
    elif checked and c.writable and not outcomes6.gate_open(db, r):
        passed = (
            bool(
                db.execute(
                    """SELECT 1 FROM checks WHERE job=? AND scheduler='gate7'
        AND identity=? AND required=1 AND reused=0 AND code=0 AND at BETWEEN ? AND ?""",
                    (r["id"], s["revision"], r["created"], r["gate_at"]),
                ).fetchone()
            )
            or None
        )
    graded = r["feedback"] == 1 and r["quality"] == "accepted"
    # A test rerun proves tested behavior. Untested deliverables still need an
    # independent grade or a current revision review on the measured change.
    reviewed = (
        r["gate_review"] == "pass"
        and r["review"] == "pass"
        and current
        and outcomes6.confirmed_review(db, r)
    )
    failed_review = "fail" in (r["review"], r["gate_review"])
    functional = None
    if (
        r["quality"] == "failed"
        or r["regression"]
        or (r["corrected"] and not graded)
        or r["routing_error"]
        or failed_review
    ):
        functional = False
    elif (
        bound
        and checked
        and r["quality"] != "partial"
        and (not c.destinations or s["outputs"] == 1)
        and (graded or (reviewed and passed and not s["test_changed"]))
    ):
        functional = True
    ambiguous = set(c.limits) & {
        "no_execution",
        "no_browser",
        "no_tests",
        "deployment",
        "commit",
        "sampled",
        "has_attachments",
        "implicit_target",
        "deletion",
        "execute_attachment",
        "conflict",
    }
    compliant = (
        False
        if violation
        else True
        if current
        and not ambiguous
        and s["paths_ok"] == 1
        and c.writable == bool(r["writable"])
        else None
    )
    terminal = {"canceled": "cancelled", "interrupted": "cancelled"}.get(
        r["status"], r["status"]
    )
    if terminal == "unverified" and (passed is False or functional is False):
        terminal = "failed"
    e = core.Evidence(
        terminal,
        r["changed"],
        bool(r["final_answer"]) if r["final_answer"] is not None else None,
        bool(s["paths_ok"]) if current and s["paths_ok"] is not None else None,
        passed,
        True if checked else None,
        True if reviewed else False if failed_review else None,
        packages if r["package_counts"] else None,
        functional,
        compliant,
        agents if r["observed"] is not None else None,
    )
    verdict = core.compare(c, e)
    if verdict.status == "unverified":
        reasons = list(verdict.reasons)
        for key, value in (
            ("tests", passed if c.writable else True),
            (
                "review",
                reviewed
                if c.review or r["gate_review"] in ("pass", "missing")
                else True,
            ),
            ("packages", packages),
            ("agents", agents),
            ("delivered", e.delivered),
            ("revision", checked),
            ("functional", functional),
            ("outputs", not c.destinations or current and s["outputs"] == 1),
        ):
            if not value and key not in reasons:
                reasons.append(key)
        verdict = replace(verdict, reasons=tuple(reasons))
    if graded and r["corrected"] and verdict.status == "verified_success":
        verdict = core.Verdict("partial_success", ("corrected",), verdict.violation)
    return verdict, not r[
        "corrected"
    ] and bound and agents and c.permission_source == "confirmed_plan" and r[
        "mode"
    ] == "auto" and r["choice_reason"] in (
        "prior",
        "history",
        "semantic",
    ) and not failed_review


def report(db, observed):
    import learn8

    if not verification.has_table(db, "contracts8"):
        return {"policy": "shadow", "contracts": 0, "historical_unbound": len(observed)}
    counts = Counter()
    causes = Counter()
    rows = []
    unbound = 0
    invalid = 0
    for r in observed:
        job = r["id"]
        v = gate_proof(db, job)
        if not v:
            unbound += 1
            continue
        try:
            c = core.Contract.decode(*v)
            s = db.execute("SELECT * FROM observations8 WHERE job=?", (job,)).fetchone()
            result, eligible = assess(db, r, c, s)
            first = (
                outcomes6.first_attempt(db, r)
                if result.status == "verified_success"
                else False
            )
            roles = tuple(
                child["role"] for child in json.loads(r["observed_roles"] or "[]")
            )
            tools = tuple(json.loads(r["tools"] or "[]"))
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RecursionError,
            sqlite3.Error,
        ):
            invalid += 1
            counts["unverified"] += 1
            rows.append({"job": job, "status": "unverified", "eligible": False})
            continue
        counts[result.status] += 1
        causes.update(result.reasons)
        rows.append(
            dict(
                r,
                job=job,
                roles=roles,
                status=result.status,
                first=first,
                ledger=r["ledger7"] if "ledger7" in set(r.keys()) else None,
                eligible=eligible,
                contract=c.seal,
                strategy=core.VERSION,
                scope=c.investigation,
                context=r["context_percent"],
                tools=tools,
                review=c.review or r["gate_review"] in ("pass", "missing"),
                violation=result.violation,
                claimed=None,
                rework=bool(r["retries"] or r["provider_retries"] or r["corrected"])
                if r["retries"] is not None and r["provider_retries"] is not None
                else None,
            )
        )
    return {
        "version": core.VERSION,
        "policy": "shadow",
        "contracts": len(rows),
        "invalid": invalid,
        "historical_unbound": unbound,
        "results": dict(counts),
        "causes": dict(causes),
        "learning": learn8.report(rows),
    }
