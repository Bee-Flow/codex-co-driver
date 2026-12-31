"""One authoritative cumulative counter per provider call. No prompts or prices in USD."""

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

CAT = json.loads(
    Path(__file__).with_name("rates7.json").read_bytes(), parse_float=Decimal
)
ROLES = {
    "lead",
    "adviser",
    "scout",
    "analyst",
    "reviewer",
    "visual",
    "engineer",
    "ui_writer",
    "other",
}
SPEEDS = {"standard", "fast", "ultrafast"}
KEYS = ("input", "cached", "output", "reasoning")
WIRE = ("inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens")
SCHEMA = """CREATE TABLE IF NOT EXISTS calls7(
 event TEXT PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 model TEXT, role TEXT, speed TEXT, input INTEGER, cached INTEGER, output INTEGER, reasoning INTEGER,
 retry INTEGER, complete INTEGER, version TEXT, nano INTEGER, saved INTEGER, conflict INTEGER DEFAULT 0)"""
JOBS = """CREATE TABLE IF NOT EXISTS costs7(
 job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
 closed INTEGER, complete INTEGER, decision_ms REAL, lookup_ms REAL, failed_advice INTEGER,
 affinity TEXT)"""


def init(db):
    db.execute(SCHEMA)
    db.execute("CREATE INDEX IF NOT EXISTS calls7_job ON calls7(job)")
    db.execute(JOBS)


def numbers(usage):
    def item(k):
        n = (usage or {}).get(k)
        return n if type(n) is int and 0 <= n <= 10**12 else None

    a, b, c, d = map(item, WIRE)
    if a is not None and b is not None and b > a:
        b = None
    if c is not None and d is not None and d > c:
        d = None
    return a, b, c, d


def price(model, speed, usage, *, card=CAT, day=None):
    """Integer nano-credits preserve fractional rates and exact summation."""
    a, b, c, d = numbers(usage)
    if usage and usage.get("reasoningOutputTokens") is not None and d is None:
        return None
    rates = card["models"].get(model)
    if rates is None or speed not in SPEEDS or None in (a, b, c):
        return None
    if "totalTokens" in usage and (
        type(usage["totalTokens"]) is not int or usage["totalTokens"] != a + c
    ):
        return None
    if day is None:
        day = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    x, y, z, fast, ultra = rates
    mult = 1
    if speed == "fast":
        if not fast:
            return None
        mult = card["fast_credits"]
    if speed == "ultrafast":
        if not ultra:
            return None
        sale = card["ultrafast_purchased_promo"]
        mult = (
            sale["credits"]
            if model in sale["models"] and day < sale["until_exclusive_pacific"]
            else card["ultrafast_credits"]
        )
    return int(((a - b) * x + b * y + c * z) * mult * 1000), int(
        b * (x - y) * mult * 1000
    )


def record(
    db,
    job_id,
    event_id,
    model,
    role,
    speed,
    usage,
    *,
    retry=False,
    complete=True,
    day=None,
):
    """Stable event IDs are independent of source. Never add cumulative updates."""
    if not event_id:
        raise ValueError("Missing call identity")
    event = hashlib.sha256(event_id.encode()).hexdigest()
    model = (
        model
        if isinstance(model, str) and re.fullmatch(r"gpt-[a-z0-9.-]{1,48}", model)
        else None
    )
    speed = speed if speed in SPEEDS else None
    if role not in ROLES:
        role = "other"
        complete = False
    a, b, c, d = numbers(usage)
    q = price(model, speed, usage, day=day)
    prior = db.execute(
        "SELECT job,model,role,speed,input,cached,output,reasoning,retry,version,complete,conflict FROM calls7 WHERE event=?",
        (event,),
    ).fetchone()
    if prior:
        old = tuple(prior)
        if old[-1] or old[:4] != (job_id, model, role, speed) or old[8] != int(retry):
            db.execute(
                "UPDATE calls7 SET conflict=1,complete=0 WHERE event=?", (event,)
            )
            db.execute(
                "INSERT OR REPLACE INTO costs7(job,closed,complete,failed_advice) VALUES(?,0,0,1)",
                (job_id,),
            )
            return
        prev = old[4:8]
        if prev == (a, b, c, d):
            if old[10] == int(bool(complete and q)) or old[9] != CAT["version"]:
                return
            if old[10]:
                db.execute(
                    "UPDATE calls7 SET complete=0,conflict=1 WHERE event=?", (event,)
                )
                return
        # A smaller late snapshot is stale. Incomparable counters are suspect.
        known = [
            (i, j)
            for i, j in zip(prev, (a, b, c, d))
            if i is not None and j is not None
        ]
        if any(i > j for i, j in known):
            if all(i >= j for i, j in known):
                return
            db.execute(
                "UPDATE calls7 SET conflict=1,complete=0 WHERE event=?", (event,)
            )
            return
        if old[9] != CAT["version"] or (q is None and None not in prev[:3]):
            db.execute(
                "UPDATE calls7 SET conflict=1,complete=0 WHERE event=?", (event,)
            )
            return
    db.execute(
        "INSERT OR REPLACE INTO calls7 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
        (
            event,
            job_id,
            model,
            role,
            speed,
            a,
            b,
            c,
            d,
            int(retry),
            int(bool(complete and q)),
            CAT["version"],
            *(q or (None, None)),
        ),
    )


def close(db, job_id, complete=True):
    db.execute(
        """INSERT INTO costs7(job,closed,complete) VALUES(?,1,?) ON CONFLICT(job)
      DO UPDATE SET closed=1,complete=excluded.complete""",
        (job_id, int(complete)),
    )


def begin(db, job, plan):
    info = plan.get("insight") or {}
    used = info.get("advisor")
    unresolved = (
        info.get("unmetered")
        or info.get("reused")
        or bool(used and not info.get("usage"))
    )
    db.execute(
        "INSERT OR IGNORE INTO costs7(job,closed,complete,decision_ms,lookup_ms,failed_advice,affinity) VALUES(?,0,0,?,?,?,?)",
        (
            job,
            plan.get("decision_ms"),
            info.get("lookup_ms"),
            int(bool(unresolved)),
            plan.get("affinity7"),
        ),
    )
    if used and not info.get("reused"):
        record(
            db,
            job,
            "adviser:" + plan["plan_id"],
            used,
            "adviser",
            "standard",
            info.get("usage"),
        )


def aggregate(rows):
    def known(k):
        vals = [r[k] for r in rows]
        return sum(vals) if rows and None not in vals else None

    result = {k: known(k) for k in KEYS}
    a, b, c, _ = result.values()
    result.update(
        total=a + c if None not in (a, c) else None,
        uncached=a - b if None not in (a, b) else None,
        cache_ratio=b / a if a and b is not None else None,
        credits=known("nano") / 1e9 if known("nano") is not None else None,
        cache_savings=known("saved") / 1e9 if known("saved") is not None else None,
        calls=len(rows),
    )
    return result


def groups(rows, key):
    by = defaultdict(list)
    for r in rows:
        by[r[key] or "unknown"].append(r)
    return {k: aggregate(g) for k, g in by.items()}


def read_job(db, job_id):
    try:
        job = db.execute("SELECT * FROM costs7 WHERE job=?", (job_id,)).fetchone()
    except sqlite3.OperationalError:
        return None
    if not job:
        return None
    rows = list(db.execute("SELECT * FROM calls7 WHERE job=?", (job_id,)))
    full = bool(
        job["closed"]
        and job["complete"]
        and job["failed_advice"] == 0
        and rows
        and all(r["complete"] and not r["conflict"] for r in rows)
        and any(r["role"] == "lead" for r in rows)
    )
    rows = [r for r in rows if not r["conflict"]]
    result = aggregate(rows)

    def overhead(f):
        selected = [r for r in rows if f(r)]
        return aggregate(selected)["credits"] if selected else 0 if full else None

    result.update(
        complete=full,
        retry_calls=sum(r["retry"] for r in rows),
        helpers=sum(r["role"] not in ("lead", "adviser") for r in rows),
        by_role=groups(rows, "role"),
        lead_models=groups([r for r in rows if r["role"] == "lead"], "model"),
        by_model=groups(rows, "model"),
        decision_ms=job["decision_ms"],
        lookup_ms=job["lookup_ms"],
        affinity=job["affinity"],
        versions=sorted({r["version"] for r in rows}),
        overheads={
            "adviser": overhead(lambda r: r["role"] == "adviser"),
            "helpers": overhead(lambda r: r["role"] not in ("adviser", "lead")),
            "retry": overhead(lambda r: r["retry"]),
            "review": overhead(lambda r: r["role"] == "reviewer"),
            "switch": None,
            "transfer": None,
        },
    )
    if not full:
        result["observed"] = aggregate([r for r in rows if not r["conflict"]])
        for k in (
            *KEYS,
            "total",
            "uncached",
            "cache_ratio",
            "credits",
            "cache_savings",
        ):
            result[k] = None
    return result


def report(db):
    try:
        rows = db.execute("SELECT * FROM calls7 WHERE conflict=0").fetchall()
        counts = db.execute("SELECT count(*),sum(conflict) FROM calls7").fetchone()
        jobs = db.execute("SELECT job FROM costs7").fetchall()
    except sqlite3.OperationalError:
        return {"coverage": "unavailable"}
    measured = [read_job(db, j[0]) for j in jobs]
    full = [r for r in measured if r and r["complete"]]

    def timing(key):
        from statistics import median

        samples = [j[key] for j in measured if j and j[key] is not None]
        return {"n": len(samples), "median_ms": median(samples) if samples else None}

    def overhead(key):
        vals = [j["overheads"][key] for j in full]
        return sum(vals) if vals and None not in vals else None

    return {
        "catalog": CAT["version"],
        "timing": {k: timing(k) for k in ("decision_ms", "lookup_ms")},
        "complete_job_overheads": {
            k: overhead(k)
            for k in ("adviser", "review", "helpers", "retry", "transfer", "switch")
        },
        "unknown": [
            "agent_effectiveness",
            "false_completion_rate",
            "time_to_first_action",
            "queue_wait",
            "routing_accuracy",
            "cpu",
            "gpu",
            "ram",
        ],
        "jobs": len(jobs),
        "complete": len(full),
        "conflicts": counts[1] or 0,
        "observed": aggregate(rows),
        "by_role": groups(rows, "role"),
        "by_model": groups(rows, "model"),
        "by_speed": groups(rows, "speed"),
        "by_catalog": groups(rows, "version"),
        "review_due": datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        >= CAT["review_after"],
        "observed_complete_credits": sum(j["credits"] for j in full) if full else None,
        "subscription_usage": None,
        "financial_cost": None,
        "avoided_duplicate_context": None,
    }


def affinity(db, plan, context):
    """Same-project, exact prior turn only. Never assume a transferable KV cache."""
    if not context or not context.get("id") or not plan.get("followup"):
        return None
    try:
        row = db.execute(
            "SELECT actual FROM jobs WHERE id=?", (context["id"],)
        ).fetchone()
        if not row or not row[0]:
            return None
        return "stay" if row[0] == plan["model"] else "switch"
    except sqlite3.Error:
        return None


def scenario(
    model, cached, input_tokens, output_tokens, *, transfer=None, speed="standard"
):
    """Counterfactual only. An unknown transfer or unknown cache is not free."""
    if (
        type(transfer) is not int
        or transfer < 0
        or type(input_tokens) is not int
        or input_tokens < 0
        or type(cached) is not int
        or not 0 <= cached <= input_tokens
    ):
        return None
    charge = price(
        model,
        speed,
        {
            "inputTokens": input_tokens + transfer,
            "cachedInputTokens": cached,
            "outputTokens": output_tokens,
        },
    )
    return charge[0] / 1e9 if charge else None


def forecast(db, p, relation):
    """Shadow, matched workload and same transition class. No live exploration."""
    from statistics import median

    if relation not in ("stay", "switch") or p.get("choice_reason") in {
        "override",
        "history",
    }:
        return []
    try:
        # Keep a strict cap on foreground work. Unknowns block a price estimate.
        rows = db.execute(
            """SELECT j.id,j.thread,j.session,j.actual,j.actual_effort,j.elapsed,j.retries,j.provider_retries,j.escalations,
          j.corrected,j.regression,c.affinity,j.status,e.state,a.final_answer,j.tests,j.review,e.needs_review
          FROM costs7 c JOIN jobs j ON j.id=c.job
          LEFT JOIN observation4 a ON a.job=j.id LEFT JOIN turn_evidence e ON e.job=j.id
          WHERE j.category=? AND j.language=? AND j.project=? AND j.risk=? AND j.complexity=? AND j.slots=?
          AND j.measured=1 AND j.mixed=0 AND j.choice_reason IN ('prior','semantic','history')
          AND j.mode='auto' AND j.origin='prompt' AND j.writable=? AND j.candidate_set=? AND c.affinity IN ('stay','switch')
          ORDER BY j.created DESC LIMIT 120""",
            (
                p["category"],
                p["language"],
                p["project"],
                p["risk"],
                p["complexity"],
                p["parallelism"],
                int(not p["read_only"]),
                p["candidate_set"],
            ),
        ).fetchall()
    except (sqlite3.Error, KeyError):
        return []
    arms = defaultdict(list)
    seen = set()
    for r in rows:
        key = r["thread"] or r["session"]
        if not key or key in seen:
            continue
        seen.add(key)
        arms[(r["actual"], r["actual_effort"], r["affinity"])].append(r)
    result = []
    for (model, reason, aff), group in arms.items():
        if aff != relation or len(group) < 30 or not model or not reason:
            continue
        obs = [read_job(db, r["id"]) for r in group]
        if not all(
            j
            and j["complete"]
            and set(j["lead_models"]) == {model}
            and j["versions"] == [CAT["version"]]
            for j in obs
        ):
            continue
        if any(
            r["elapsed"] is None
            or any(r[k] is None for k in ("retries", "provider_retries", "escalations"))
            for r in group
        ):
            continue

        def mid(k, obs=obs):
            return median(j[k] for j in obs)

        total = sum(j["input"] for j in obs)
        result.append(
            {
                "model": model,
                "effort": reason,
                "relation": aff,
                "n": len(group),
                "cache_fraction": sum(j["cached"] for j in obs) / total
                if total
                else None,
                "median_new_input": mid("uncached"),
                "median_output": mid("output"),
                "median_credits": mid("credits"),
                "median_seconds": None
                if any(j["retry_calls"] for j in obs)
                else median(r["elapsed"] for r in group),
                "transfer_tokens": None,
                "recorded_retries": sum(
                    bool(r["retries"] or r["provider_retries"] or j["retry_calls"])
                    for r, j in zip(group, obs)
                )
                / len(group),
                "escalations": sum(bool(r["escalations"]) for r in group) / len(group),
            }
        )
    return result
