"""Minimal outcome ledger. Only closed vocabularies and numeric measurements cross this boundary."""

import hashlib
import math
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from statistics import median

import discovery

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, created REAL NOT NULL, updated REAL NOT NULL,
 session TEXT, turn TEXT, workspace TEXT, thread TEXT, origin TEXT,
 category TEXT, language TEXT, project TEXT, complexity INTEGER, risk TEXT,
 mode TEXT, role TEXT, selected TEXT, effort TEXT, candidate_set TEXT,
 actual TEXT, actual_effort TEXT, confidence REAL, slots INTEGER,
 duration_est INTEGER, elapsed REAL, input INTEGER, cached INTEGER, output INTEGER,
 context_percent REAL, host_free_gib REAL, load REAL, router_cpu_ms REAL,
 tools TEXT, status TEXT, tests TEXT, review TEXT, quality TEXT,
 retries INTEGER DEFAULT 0, escalations INTEGER DEFAULT 0,
 corrected INTEGER DEFAULT 0, regression INTEGER DEFAULT 0,
 phase TEXT, issue TEXT, revision INTEGER DEFAULT 0, measured INTEGER DEFAULT 0,
 UNIQUE(session, turn)
);
CREATE INDEX IF NOT EXISTS by_category ON jobs(category, language, complexity, candidate_set);
CREATE INDEX IF NOT EXISTS by_created ON jobs(created);
CREATE INDEX IF NOT EXISTS by_thread ON jobs(thread);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
"""
ATTEMPTS = """
CREATE TABLE IF NOT EXISTS attempts (
  job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL, run TEXT, model TEXT, effort TEXT, role TEXT,
  actual TEXT, actual_effort TEXT, state TEXT, elapsed REAL, input INTEGER,
  cached INTEGER, output INTEGER, context_percent REAL, signal TEXT,
  PRIMARY KEY (job,ordinal), UNIQUE(run)
);
"""
RETENTION_DAYS = 90
MAX_ROWS = 10000
ACTIVE = ("starting", "running", "verifying", "recovering")
PHASES = (
    "intake",
    "map",
    "baseline",
    "contracts",
    "transform",
    "implementation",
    "verification",
    "review",
    "integration",
    "delivery",
)
ISSUES = (
    "regression",
    "scope",
    "complexity",
    "contracts",
    "inefficient",
    "finding",
    "failed",
    "interrupted",
    "blocked",
    "correction",
)
EVIDENCE = ("pass", "fail", "na", "unknown")
OUTCOMES = ("accepted", "failed", "partial", "unknown")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:32] if value else None


def initialize(db):
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=3000")
    db.execute("PRAGMA secure_delete=ON")
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("PRAGMA user_version").fetchone()[0] == 0:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.execute("PRAGMA user_version=1")
        db.commit()
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] == 1:
            db.execute(ATTEMPTS)
            db.execute("ALTER TABLE jobs ADD COLUMN feedback INTEGER DEFAULT 0")
            db.execute("ALTER TABLE jobs ADD COLUMN lease TEXT")
            db.execute("ALTER TABLE jobs ADD COLUMN writable INTEGER DEFAULT 0")
            db.execute("PRAGMA user_version=2")
        db.commit()

    if db.execute("PRAGMA user_version").fetchone()[0] == 2:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] == 2:
            for table in ("jobs", "attempts"):
                db.execute(
                    f"ALTER TABLE {table} ADD COLUMN provider_retries INTEGER DEFAULT 0"
                )
                db.execute(f"ALTER TABLE {table} ADD COLUMN mixed INTEGER DEFAULT 0")
            db.execute("PRAGMA user_version=3")
        db.commit()
    if db.execute("PRAGMA user_version").fetchone()[0] == 3:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] == 3:
            db.execute("ALTER TABLE jobs ADD COLUMN migrating INTEGER DEFAULT 0")
            db.execute("UPDATE jobs SET migrating=1 WHERE category='migration'")
            db.execute(
                "ALTER TABLE jobs ADD COLUMN choice_reason TEXT DEFAULT 'unknown'"
            )
            db.execute("PRAGMA user_version=4")
        db.commit()
    import adapter8
    import cost7
    import evidence4
    import resume8f

    resume8f.initialize(db)
    cost7.init(db)
    adapter8.initialize(db)
    db.execute(evidence4.SCHEMA)
    db.execute("""CREATE TABLE IF NOT EXISTS route_commits(
        id TEXT PRIMARY KEY, expires REAL, slots INTEGER, proof TEXT, session TEXT, payload TEXT, claimed INTEGER DEFAULT 0, workspace TEXT, writing INTEGER
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS route_outcomes(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        plan_id TEXT UNIQUE, version INTEGER, goal TEXT, shadow TEXT, classifier TEXT,
        routing_error INTEGER DEFAULT 0, planned_roles TEXT, observed_roles TEXT, workspace TEXT
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS review_exclusions(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS impact_scope5(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        root TEXT NOT NULL
    )""")
    # Optional extension. The pre-team router can keep using its own schema.
    db.execute("""CREATE TABLE IF NOT EXISTS delegations(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        requested INTEGER, observed INTEGER, completed INTEGER, failed INTEGER
    )""")
    # Optional extension. The previous installation can still read this database.
    db.execute("""CREATE TABLE IF NOT EXISTS turn_evidence(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        scope TEXT, needs_review INTEGER, solo INTEGER, peak_helpers INTEGER,
        revision TEXT, changed INTEGER, checks TEXT, review TEXT, commands TEXT,
        state TEXT, seconds REAL, exit_code INTEGER, checked_at REAL
    )""")


@contextmanager
def database():
    discovery.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(discovery.STATE / "history.sqlite", timeout=3)) as db:
        initialize(db)
        with db:
            if time.time() - float(setting(db, "maintenance", "0")) >= 86400:
                maintain(db)
            yield db


def setting(db, key, default="auto"):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_value(db, key, value):
    db.execute("INSERT OR REPLACE INTO settings VALUES(?, ?)", (key, str(value)))


def maintain(db):
    now = time.time()
    db.execute("DELETE FROM jobs WHERE created < ?", (now - RETENTION_DAYS * 86400,))
    db.execute(
        "DELETE FROM jobs WHERE id IN (SELECT id FROM jobs ORDER BY created DESC LIMIT -1 OFFSET ?)",
        (MAX_ROWS,),
    )
    db.execute(
        "UPDATE jobs SET status='stale' WHERE updated < ? AND status IN (?,?,?,?)",
        (now - 86400, *ACTIVE),
    )
    db.execute("PRAGMA optimize")
    set_value(db, "maintenance", now)


def begin(db, result, cwd, origin, session="", turn="", lease=None):
    now = time.time()
    job = secrets.token_hex(8)
    host = result["resources"]
    record = {
        "id": job,
        "created": now,
        "updated": now,
        "session": digest(session),
        "turn": digest(turn),
        "workspace": digest(str(cwd.resolve())),
        "origin": origin,
        "lease": lease,
        "writable": int(not result["read_only"]),
        "migrating": int(
            result.get("migrating", False) or result["category"] == "migration"
        ),
        "choice_reason": result.get("choice_reason", "prior")
        if result.get("choice_reason", "prior")
        in ("prior", "fallback", "override", "history", "semantic")
        else "unknown",
        "category": result["category"],
        "language": result["language"],
        "project": result["project"],
        "complexity": result["complexity"],
        "risk": result["risk"],
        "mode": result["mode"],
        "role": result["role"],
        "selected": result["model"],
        "effort": result["effort"],
        "candidate_set": result["candidate_set"],
        "confidence": result["confidence"],
        "slots": result["parallelism"],
        "duration_est": result["estimated_minutes"],
        "host_free_gib": host["memory_gib"]["MemAvailable"],
        "load": host["load"],
        "router_cpu_ms": result["router_cpu_ms"],
        "status": "starting" if origin == "launcher" else "running",
        "tests": "unknown",
        "review": "unknown",
        "quality": "unknown",
        "phase": "intake",
    }
    columns = ",".join(record)
    values = ",".join(":" + key for key in record)
    inserted = db.execute(
        f"INSERT INTO jobs({columns}) VALUES({values}) ON CONFLICT(session,turn) DO NOTHING",
        record,
    )
    team = result.get("team") or {}
    if inserted.rowcount and result.get("version") == 2:
        import json

        import evidence4
        import routeplan

        evidence4.record(db, job, result)
        import adapter8
        import cost7

        cost7.begin(db, job, result)
        adapter8.register(db, job, result)
        if (
            result.get("restricted") is False
            and not result["read_only"]
            and result.get("write_scope", result.get("scope")) == "project"
            and not result.get("implicit_target")
            and (cwd / ".git").exists()
        ):
            db.execute(
                "INSERT INTO impact_scope5(job,root) VALUES(?,?)",
                (job, digest(str(cwd.resolve()))),
            )
        shadow = result.get("shadow") or {}
        db.execute(
            """INSERT INTO route_outcomes(job,plan_id,version,goal,shadow,classifier,planned_roles,workspace)
            VALUES(?,?,?,?,?,?,?,?)""",
            (
                job,
                result["plan_id"],
                2,
                result["primary_goal"],
                shadow.get("intent"),
                shadow.get("version"),
                json.dumps([step["native"] for step in team.get("steps", [])]),
                routeplan.workspace(cwd),
            ),
        )
        db.execute(
            "DELETE FROM route_commits WHERE id=? OR expires<=?",
            (result["plan_id"], now),
        )
    if inserted.rowcount and (origin == "launcher" or (session and turn)):
        requested = (
            len(team.get("steps", []))
            if origin == "launcher"
            or result.get("version") == 2
            or result.get("agents_requested")
            and not team.get("solo")
            else team.get("request_count")
        )
        db.execute(
            "INSERT INTO delegations(job,requested) VALUES(?,?)", (job, requested)
        )
        if "reviewer" in result.get("forbidden_roles", ()):
            db.execute("INSERT INTO review_exclusions(job) VALUES(?)", (job,))
        db.execute(
            "INSERT INTO turn_evidence(job,scope,needs_review,solo) VALUES(?,?,?,?)",
            (
                job,
                (
                    result.get("scope", "focused")
                    if result["read_only"]
                    else result.get("write_scope", result.get("scope", "focused"))
                ),
                int(
                    result.get("independent_review", False) and not result["read_only"]
                ),
                int(bool(team.get("solo"))),
            ),
        )
    if origin == "launcher":
        add_attempt(db, job, 0, result)
    if session and turn:
        return db.execute(
            "SELECT id FROM jobs WHERE session=? AND turn=?",
            (digest(session), digest(turn)),
        ).fetchone()[0]
    return job


def add_attempt(db, job, ordinal, plan):
    if ordinal > 0:
        # A retry keeps the original policy, never a previous turn's pass or child counts.
        db.execute(
            """UPDATE turn_evidence SET revision=NULL,changed=NULL,checks=NULL,review=NULL,
            commands=NULL,state=NULL,seconds=NULL,exit_code=NULL,checked_at=NULL,peak_helpers=NULL
            WHERE job=?""",
            (job,),
        )
        db.execute(
            "UPDATE delegations SET observed=NULL,completed=NULL,failed=NULL WHERE job=?",
            (job,),
        )
        update(db, job, turn=None, tests="unknown", review="unknown")
    db.execute(
        "INSERT INTO attempts(job,ordinal,model,effort,role,state) VALUES(?,?,?,?,?,?)",
        (job, ordinal, plan["model"], plan["effort"], plan["role"], "starting"),
    )


def record_attempt(db, job, ordinal, **fields):
    allowed = {
        "run",
        "actual",
        "actual_effort",
        "state",
        "signal",
        "elapsed",
        "input",
        "cached",
        "output",
        "context_percent",
        "provider_retries",
        "mixed",
    }
    if not fields or not fields.keys() <= allowed:
        raise ValueError("Invalid attempt field")
    clause = ", ".join(f"{key}=:{key}" for key in fields)
    db.execute(
        f"UPDATE attempts SET {clause} WHERE job=:job AND ordinal=:ordinal",
        dict(fields, job=job, ordinal=ordinal),
    )


def attempts(db, job):
    return [
        dict(row)
        for row in db.execute(
            "SELECT * FROM attempts WHERE job=? ORDER BY ordinal", (job,)
        )
    ]


def get(db, job):
    row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
    if not row:
        raise ValueError("Unknown or expired router job")
    return dict(row)


def update(db, job, **fields):
    allowed = {
        "actual",
        "actual_effort",
        "elapsed",
        "input",
        "cached",
        "output",
        "context_percent",
        "tools",
        "status",
        "tests",
        "review",
        "quality",
        "retries",
        "escalations",
        "corrected",
        "regression",
        "phase",
        "issue",
        "thread",
        "session",
        "turn",
        "measured",
        "feedback",
        "provider_retries",
        "mixed",
    }
    if not fields.keys() <= allowed:
        raise ValueError("Invalid measurement field")
    fields["updated"] = time.time()
    assignments = ", ".join(f"{key}=:{key}" for key in fields)
    db.execute(
        f"UPDATE jobs SET {assignments}, revision=revision+1 WHERE id=:job",
        dict(fields, job=job),
    )


def requires_review(record):
    return record["risk"] == "high" or (
        record["mode"] == "quality" and record["complexity"] >= 3
    )


def lacks_evidence(record, tests, review):
    return (
        (requires_review(record) and review != "pass")
        or (record["writable"] and tests == "unknown")
        or (
            record["writable"]
            and (record["migrating"] or record["category"] == "migration")
            and tests != "pass"
        )
    )


def grade(record):
    if not record["feedback"] or record["quality"] == "unknown":
        return None
    if (
        record["quality"] != "accepted"
        or record["tests"] == "fail"
        or record["review"] == "fail"
        or record["regression"]
        or record["corrected"]
    ):
        return 0
    if (
        record["tests"] not in ("pass", "na")
        or lacks_evidence(record, record["tests"], record["review"])
        or record["status"] in ("failed", "blocked", "unverified")
    ):
        return None
    return 1


def wilson(success, n):
    # Conservative 99% binomial interval. No data never beats actual observations.
    z = 2.576
    p = success / n
    center = p + z * z / (2 * n)
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return ((center - spread) / (1 + z * z / n), (center + spread) / (1 + z * z / n))


def routing_summary(db):
    """Report differences, separately from rated errors. Null telemetry stays unscored."""
    return dict(
        db.execute("""SELECT count(*) AS plans,
      count(CASE WHEN r.routing_error=1 THEN 1 END) AS wrong_route_reports,
      count(r.shadow) AS shadow_predictions,
      count(CASE WHEN r.shadow<>j.category THEN 1 END) AS shadow_category_disagreements,
      count(CASE WHEN j.actual IS NOT NULL AND j.actual_effort IS NOT NULL AND j.mixed=0 THEN 1 END) AS measured_leads,
      count(CASE WHEN j.actual IS NOT NULL AND j.actual_effort IS NOT NULL AND j.mixed=0
        AND (j.actual<>j.selected OR j.actual_effort<>j.effort) THEN 1 END) AS lead_mismatches,
      count(roles) AS measured_teams,
      count(CASE WHEN roles<>json(r.planned_roles) THEN 1 END) AS different_team_sequences
      FROM (SELECT *, CASE WHEN observed_roles IS NOT NULL AND NOT EXISTS
        (SELECT 1 FROM json_each(observed_roles) WHERE json_extract(value,'$.role') IS NULL)
        THEN (SELECT json_group_array(json_extract(value,'$.role')) FROM json_each(observed_roles))
        END AS roles FROM route_outcomes) r JOIN jobs j ON j.id=r.job""").fetchone()
    )


def team_summary(db):
    """Keep requested counts separate from direct provider-native observations."""
    return dict(
        db.execute("""SELECT count(*) AS measured_turns,
        count(CASE WHEN requested>0 THEN 1 END) AS team_requests,
        count(CASE WHEN requested>0 AND observed>0 THEN 1 END) AS requests_with_agents,
        coalesce(sum(observed),0) AS agents, coalesce(sum(completed),0) AS completed,
        coalesce(sum(failed),0) AS failed FROM delegations WHERE observed IS NOT NULL""").fetchone()
    )


def _first_pass(db, row):
    """Require the graph and final-answer receipts on versioned prompt routes."""
    if row["mixed"] or row["choice_reason"] == "override" or row["mode"] != "auto":
        return None
    if row["origin"] == "prompt":
        import evidence4

        observation = next(evidence4.observations(db, row["id"]), None)
        if observation is not None:
            return evidence4.sample(db, observation)
        if db.execute(
            "SELECT 1 FROM observation4 WHERE job=?", (row["id"],)
        ).fetchone():
            return None
    # Legacy jobs predate the graph ledger.
    score = grade(row)
    if score is None:
        return None
    return int(
        score
        and not row["retries"]
        and not row["provider_retries"]
        and not row["escalations"]
    )


def _superseded(db):
    """Suppress old positives even when the correction itself has no grade."""
    latest = {}
    for row in db.execute("""SELECT thread,session,max(created) FROM jobs
      WHERE corrected=1 OR regression=1 GROUP BY thread,session"""):
        for key in row[:2]:
            if key:
                latest[key] = max(latest.get(key, 0), row[2])
    return latest


def prefer_solo(db, plan):
    """Suppress optional help only on separated 99% first-pass intervals in matched cohorts."""
    try:
        rows = db.execute(
            """SELECT j.*, d.observed FROM jobs j JOIN delegations d ON d.job=j.id
        WHERE j.category=:category AND j.language=:language AND j.project=:project
        AND j.complexity=:complexity AND j.risk=:risk AND j.candidate_set=:candidate_set
        AND j.actual=:model AND j.actual_effort=:effort AND j.actual=j.selected AND j.actual_effort=j.effort
        AND j.feedback=1 AND j.mixed=0 AND j.measured=1 AND j.mode='auto' AND j.origin='prompt'
        AND j.writable=:writes AND j.created>:cutoff AND d.observed IS NOT NULL
        AND (d.requested IS NULL OR (d.requested>0)=(d.observed>0))
        ORDER BY j.created DESC,j.rowid DESC""",
            dict(
                plan,
                writes=int(not plan["read_only"]),
                cutoff=time.time() - RETENTION_DAYS * 86400,
            ),
        )
    except sqlite3.OperationalError:
        return False
    superseded = _superseded(db)
    seen = set()
    samples = {False: [], True: []}
    # Learn from similar memory/load conditions on this host. A weak cohort
    # cannot relax admission or attribute pressure-related failures to a role.
    host = plan["resources"]
    cores = host.get("host_cpus", host["logical_cpus"])

    def band(memory, load):
        return memory < 20, load >= cores / 2

    current = band(host["memory_gib"]["MemAvailable"], host["load"])
    for row in rows:
        if any(
            superseded.get(row[k], 0) > row["created"] for k in ("thread", "session")
        ):
            continue
        if (
            row["host_free_gib"] is None
            or row["load"] is None
            or band(row["host_free_gib"], row["load"]) != current
        ):
            continue
        key = row["thread"] or row["session"]
        result = _first_pass(db, row)
        if not key or key in seen or result is None:
            continue
        seen.add(key)
        samples[row["observed"] > 0].append(result)
    solo, team = samples[False], samples[True]
    return (
        min(len(solo), len(team)) >= 30
        and wilson(sum(solo), len(solo))[0] > wilson(sum(team), len(team))[1]
    )


def prefer(db, cohort, baseline, available):
    """Compare like-for-like rated completions. Never use provider completion as a quality label."""
    rows = db.execute(
        """SELECT * FROM jobs WHERE category=:category AND language=:language
        AND project=:project AND complexity=:complexity AND risk=:risk AND candidate_set=:candidate_set
        AND measured=1 AND actual=selected AND actual_effort=effort AND quality!='unknown'
        AND feedback=1 AND status IN ('completed','failed','ended','unverified')
        AND created>:cutoff ORDER BY created DESC,rowid DESC""",
        dict(cohort, cutoff=time.time() - RETENTION_DAYS * 86400),
    )
    samples = {}
    superseded = _superseded(db)
    seen = set()
    for r in rows:
        if any(superseded.get(r[k], 0) > r["created"] for k in ("thread", "session")):
            continue
        key = (r["actual"], r["actual_effort"])
        result = _first_pass(db, r)
        group = r["thread"] or r["session"]
        if not group or group in seen or result is None or key not in available:
            continue
        seen.add(group)
        samples.setdefault(key, []).append((result, r))
    scores = {}
    for key, pairs in samples.items():
        if len(pairs) < 30:
            continue
        # First-pass acceptance includes user corrections and failed review.
        first = sum(ok for ok, _ in pairs)
        lower, upper = wilson(first, len(pairs))
        # No raw token tie-break. Retain the incumbent when quality is tied.
        scores[key] = (lower, upper)
    if baseline not in scores:
        return baseline
    proven = [key for key, score in scores.items() if score[0] > scores[baseline][1]]
    return max(
        proven,
        key=lambda k: scores[k][0],
        default=baseline,
    )


def stats(db):
    groups = {}
    for row in db.execute("SELECT * FROM jobs ORDER BY created DESC"):
        key = (
            row["category"],
            row["language"],
            row["actual"] or row["selected"],
            row["actual_effort"] or row["effort"],
            bool(row["actual"]),
        )
        group = groups.setdefault(
            key,
            {
                "category": key[0],
                "language": key[1],
                "model": key[2],
                "effort": key[3],
                "observed": key[4],
                "jobs": 0,
                "rated": 0,
                "passed": 0,
                "first_pass": 0,
                "escalations": 0,
                "retries": 0,
                "provider_retries": 0,
                "mixed": 0,
                "regressions": 0,
                "tokens_measured": 0,
                "input": 0,
                "cached": 0,
                "output": 0,
                "seconds": [],
            },
        )
        group["jobs"] += 1
        grade_value = grade(row)
        if grade_value is not None:
            group["rated"] += 1
            group["passed"] += grade_value
            group["first_pass"] += int(
                grade_value and row["retries"] == 0 and not row["provider_retries"]
            )
        group["regressions"] += row["regression"]
        group["escalations"] += row["escalations"]
        group["retries"] += row["retries"]
        group["provider_retries"] += row["provider_retries"]
        group["mixed"] += row["mixed"]
        if row["elapsed"] is not None:
            group["seconds"].append(row["elapsed"])
        if all(row[k] is not None for k in ("input", "cached", "output")):
            group["tokens_measured"] += 1
            for k in ("input", "cached", "output"):
                group[k] += row[k]
    for g in groups.values():
        seconds = g.pop("seconds")
        g["median_seconds"] = median(seconds) if seconds else None
        g["success_rate"] = round(g["passed"] / g["rated"], 3) if g["rated"] else None
        if not g["tokens_measured"]:
            g["input"] = g["cached"] = g["output"] = None
    return list(groups.values())


def forecast(db, cohort, model, effort):
    """Estimate time using prior measured durations, never substitute estimates for measurements."""
    query = """SELECT elapsed,coalesce(thread,session) identity FROM jobs
       WHERE category=:category AND language=:language AND project=:project AND risk=:risk
       AND complexity=:complexity AND candidate_set=:candidate_set AND measured=1
       AND status='completed' AND actual=:model AND actual_effort=:level AND elapsed>0
       AND created>:cutoff ORDER BY created DESC LIMIT 100"""
    observations: dict[str, float] = {}
    for seconds, thread in db.execute(
        query,
        dict(
            cohort,
            model=model,
            level=effort,
            cutoff=time.time() - RETENTION_DAYS * 86400,
        ),
    ):
        if thread:
            observations.setdefault(thread, float(seconds))
    if len(observations) < 5:
        return None
    return {
        "minutes": max(1, math.ceil(median(observations.values()) / 60)),
        "samples": len(observations),
    }
