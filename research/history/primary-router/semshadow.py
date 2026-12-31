"""A post-commit shadow. Results never flow back into RoutePlan or provider input."""

import fcntl
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
import discovery
import semjudge

HOME = Path.home()
RUNTIME = HOME / "smart-routing/mobius"
SCRIPT = HERE / "semshadow.py"
LIVE = HOME / ".config/t3-engineering/router"
REVISION = "int4-b80dd0a0-7b669df3"
TABLE = """CREATE TABLE IF NOT EXISTS observations(
 plan TEXT PRIMARY KEY, job TEXT UNIQUE NOT NULL, created INTEGER NOT NULL,
 version TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL,
 local TEXT NOT NULL, prediction TEXT, proposed TEXT, elapsed_ms INTEGER, inference_ms INTEGER, tokens INTEGER
)"""
PULSES = """CREATE TABLE IF NOT EXISTS signals(
 plan TEXT PRIMARY KEY, created INTEGER NOT NULL, reason TEXT NOT NULL, advice TEXT NOT NULL
)"""


def enabled():
    return (
        HERE == LIVE
        and discovery.STATE == HOME / ".local/state/t3-router"
        and not (discovery.STATE / "mobius.off").exists()
    )


@contextmanager
def ledger(timeout=0.1):
    path = discovery.STATE / "semantic.sqlite"
    if path.resolve() != path:
        raise ValueError("Unexpected state path")
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=timeout)) as db, db:
        db.execute(TABLE)
        db.execute(PULSES)
        yield db


def summary(p):
    family = p["model"].rsplit("-", 1)[-1]
    result = {
        "category": p["category"],
        "scope": p["scope"],
        "family": family if family in semjudge.TIERS.values() else "other",
        "complexity": p["complexity"],
    }
    if (
        p["category"] not in semjudge.QUESTIONS["category"]["criteria"]
        or p["scope"] not in ("focused", "project", "unspecified", "unresolved")
        or type(p["complexity"]) != int
        or not 1 <= p["complexity"] <= 5
    ):
        raise ValueError("Unexpected routing label")
    return result


def eligible(host):
    gpu = host.get("gpu_busy_percent")
    psi = host["psi10"]
    mem = host["gpu_memory_gib"]
    return (
        gpu is not None
        and 0 <= gpu <= 75
        and host["memory_gib"]["MemAvailable"] >= 14
        and not host["build_processes"]
        and host["load"] < host["host_cpus"] * 0.75
        and host["disk"]["status"] not in ("critical", "high")
        and (host["disk"].get("metadata_pct") or 0) < 95
        and all(
            psi[k] is not None and psi[k] < n
            for k, n in (("memory", 2), ("cpu", 50), ("io", 12))
        )
        and mem.get("gtt_total", 0) - mem.get("gtt_used", 0) > 7
    )


def bounded(x, maximum):
    if type(x) != int or not 0 <= x <= maximum:
        raise ValueError("Invalid metric")
    return x


def infer(text):
    # The existing launcher also takes the shared heavy lock without waiting.
    cmd = [str(RUNTIME / "isolated.sh"), str(HERE / "semworker.py")]
    with subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=RUNTIME,
        start_new_session=True,
        env=environment(),
    ) as proc:
        try:
            raw, _ = proc.communicate(text.encode(), timeout=30)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise
        if proc.returncode == 75:
            return None
        if proc.returncode or len(raw) > 4096:
            raise ValueError("Unavailable worker")
    record = json.loads(raw)
    return (
        semjudge.validate(record["output"]),
        bounded(record["ms"], 30000),
        bounded(record["tokens"], 2048),
    )


def environment():
    return {"HOME": str(HOME), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


def reserve(plan, job, local, reason, eligible_input):
    # Optional background observations must skip a contended ledger without
    # retrying inference or delaying a foreground turn.
    try:
        return _reserve(plan, job, local, reason, eligible_input)
    except sqlite3.OperationalError as exc:
        if (getattr(exc, "sqlite_errorcode", 0) & 255) in (
            sqlite3.SQLITE_BUSY,
            sqlite3.SQLITE_LOCKED,
        ):
            return False
        raise


def _reserve(plan, job, local, reason, eligible_input):
    now = int(time.time())
    status = "skipped"
    with ledger() as db:
        db.execute("BEGIN IMMEDIATE")
        for table in ("observations", "signals"):
            db.execute(
                f"DELETE FROM {table} WHERE created<? OR plan IN (SELECT plan FROM {table} ORDER BY created DESC LIMIT -1 OFFSET 1999)",
                (now - 30 * 86400,),
            )
        db.execute(
            "UPDATE observations SET status='expired' WHERE status='running' AND created<?",
            (now - 60,),
        )
        if eligible_input:
            recent = db.execute(
                "SELECT COUNT(*) FROM observations WHERE status IN ('running','error','ok','timeout') AND created>?",
                (now - 60,),
            ).fetchone()[0]
            status = "cooldown" if recent else "running"
        inserted = db.execute(
            "INSERT OR IGNORE INTO observations(plan,job,created,version,reason,status,local) VALUES(?,?,?,?,?,?,?)",
            (plan, job, now, REVISION, reason, status, json.dumps(local)),
        ).rowcount
    return bool(inserted and status == "running")


def run(data):
    import capacity
    import routing

    plan, job = data["plan"], data["job"]
    if not re.fullmatch("[0-9a-f]{32}", plan) or not re.fullmatch("[0-9a-f]{16}", job):
        return
    local = summary(dict(data["local"], model=data["local"]["family"]))
    reason = data["reason"]
    if reason not in semjudge.SELECTED.union(
        ("preference", "capacity", "context", "policy", "settled")
    ):
        return
    text = data.get("text", "")
    requested = reason in semjudge.SELECTED and 0 < len(text.encode()) <= 1100
    if not reserve(plan, job, local, reason, requested):
        return
    start = time.monotonic()
    status = "busy"
    pred = proposed = ms = tokens = None
    try:
        if not eligible(capacity.sample(HERE)) or any(
            w["remaining_percent"] <= 10 for w in discovery.quota(True)
        ):
            return
        with (discovery.STATE / "semantic.lock").open("a") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            catalog = discovery.catalog(offline=True)
            available = [
                routing.family_of(name) for name in routing.candidates(catalog)
            ]
            if not available or not enabled():
                return
            if not assets_match():
                status = "unverified"
                return
            record = infer(text)
            if record is None:
                return
            r, ms, tokens = record
            proposed = json.dumps(semjudge.compare(local, r, available))
            pred = json.dumps(r)
            status = "ok"
    except BlockingIOError:
        pass
    except subprocess.TimeoutExpired:
        status = "timeout"
    except Exception:  # noqa: BLE001 - never echo private worker exceptions
        status = "error"
    finally:
        with ledger() as db:
            db.execute(
                """UPDATE observations SET status=?,prediction=?,proposed=?,elapsed_ms=?,inference_ms=?,tokens=? WHERE plan=?""",
                (
                    status,
                    pred,
                    proposed,
                    int(1000 * (time.monotonic() - start)),
                    ms,
                    tokens,
                    plan,
                ),
            )

            # A fast execution can finish before the GPU. Preserve its first signal
            # while incorporating the delayed advisory in the same transaction.
            if pred:
                event = db.execute(
                    "SELECT reason FROM signals WHERE plan=?", (plan,)
                ).fetchone()
                if event:
                    db.execute(
                        "UPDATE signals SET advice=? WHERE plan=?",
                        (advice(event[0], local, json.loads(pred)), plan),
                    )


def queue(p, job, text):
    if p.get("version") != 2 or not enabled():
        return
    import routeplan
    import teams

    reason = "context" if p.get("has_attachments") else semjudge.gate(p)
    clean = ""
    if reason in semjudge.SELECTED:
        clean = semjudge.clean(teams.separate(routeplan.MARK.sub("", text).strip())[0])
        if not clean:
            reason = "context"
    payload = json.dumps(
        {
            "plan": p["plan_id"],
            "job": job,
            "reason": reason,
            "local": summary(p),
            "text": clean,
        },
        ensure_ascii=False,
    ).encode()
    if len(payload) > 4096:
        return
    # Fill an anonymous pipe before spawn. No dependency on a consumer reading it.
    read, write = os.pipe()
    try:
        with os.fdopen(write, "wb") as stream:
            stream.write(payload)
        proc = subprocess.Popen(
            ["/usr/bin/python3", "-I", "-B", str(SCRIPT), "observe"],
            cwd=HERE,
            env=environment(),
            stdin=read,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        threading.Thread(target=proc.wait, daemon=True).start()
    finally:
        os.close(read)


def assets_match():
    import hashlib

    files = json.loads((HERE / "semassets.json").read_text())
    for name, pin in files.items():
        path = RUNTIME / name
        if not path.is_relative_to(RUNTIME) or path.resolve() != path:
            return False
        if isinstance(pin, str):
            if hashlib.sha256(path.read_bytes()).hexdigest() != pin:
                return False
        else:
            st = path.stat()
            if [st.st_size, st.st_ino, st.st_ctime_ns] != pin:
                return False
    return bool(files)


ISSUES = {
    "repeated_failures",
    "context_pressure",
    "turn_failed",
    "verification_blocked",
    "failed",
    "regression",
    "complexity",
    "contracts",
    "inefficient",
    "finding",
    "interrupted",
}


def advice(reason, local, result):
    if reason == "context_pressure":
        return "compact_before_retry"
    if reason in ("verification_blocked", "contracts", "regression", "finding"):
        return "verify_first"
    if reason == "interrupted":
        return "check_state"
    if reason == "inefficient":
        return "reduce_scope"
    if result:
        pred = semjudge.validate(result)
        if (
            pred["complexity"] in ("hard", "systemic")
            and pred["confidence"]["complexity"] >= 0.70
            and local["complexity"] < 4
        ):
            return "review_lead_next_turn"
        if pred["work"] != "none" and pred["confidence"]["work"] >= 0.7:
            return "review_" + pred["work"]
    return "recheck_plan"


def signal_plan(plan, reason, *, tracked_only=False):
    """First signal wins. No active turn changes or retries are issued."""
    if not enabled() or reason not in ISSUES or not re.fullmatch("[0-9a-f]{32}", plan):
        return
    with ledger(0.005) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT local,prediction FROM observations WHERE plan=?", (plan,)
        ).fetchone()
        if tracked_only and not row:
            return
        db.execute(
            "DELETE FROM signals WHERE created<? OR plan IN (SELECT plan FROM signals ORDER BY created DESC LIMIT -1 OFFSET 1999)",
            (int(time.time()) - 30 * 86400,),
        )
        result = json.loads(row[1]) if row and row[1] else None
        recommendation = advice(reason, json.loads(row[0]) if row else {}, result)
        db.execute(
            "INSERT OR IGNORE INTO signals VALUES(?,?,?,?)",
            (plan, int(time.time()), reason, recommendation),
        )


def details(plan):
    if not re.fullmatch("[0-9a-f]{32}", plan):
        raise ValueError("Invalid plan id")
    with ledger() as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM observations WHERE plan=?", (plan,)).fetchone()
        signal = db.execute(
            "SELECT reason,advice FROM signals WHERE plan=?", (plan,)
        ).fetchone()
        result = dict(row) if row else {}
        for k in ("local", "prediction", "proposed"):
            if result.get(k):
                result[k] = json.loads(result[k])
        result["reassessment"] = dict(signal) if signal else None
        return result


def report():
    if not (discovery.STATE / "semantic.sqlite").exists():
        return {"mode": "shadow" if enabled() else "disabled", "n": 0}
    with ledger() as db:
        counts = dict(
            db.execute("SELECT status,count(*) FROM observations GROUP BY status")
        )
        gated = dict(
            db.execute("SELECT reason,count(*) FROM observations GROUP BY reason")
        )
        advice = dict(db.execute("SELECT reason,count(*) FROM signals GROUP BY reason"))
        changes = {k: 0 for k in ("category", "scope", "family")}
        for local, proposed in db.execute(
            "SELECT local,proposed FROM observations WHERE status='ok'"
        ):
            a, b = json.loads(local), json.loads(proposed)
            for k in changes:
                changes[k] += a[k] != b[k]
    return {
        "mode": "shadow" if enabled() else "disabled",
        "status": counts,
        "gates": gated,
        "changes": changes,
        "signals": advice,
    }


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["observe"] and enabled():
        run(json.loads(sys.stdin.buffer.read(4097)))
    elif len(sys.argv) == 3 and sys.argv[1] == "show":
        print(json.dumps(details(sys.argv[2]), indent=2))
    elif sys.argv[1:] == ["status"]:
        print(json.dumps(report(), indent=2))
    else:
        sys.exit(2)
