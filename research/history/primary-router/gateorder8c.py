"""Order local Stop results at their producer. Arrival time is not check time."""

import hashlib
import json
import os
import re
from pathlib import Path

import history

_ORDER = """CREATE TABLE IF NOT EXISTS gate_order8c(
job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
turn TEXT NOT NULL, epoch TEXT NOT NULL, seq INTEGER NOT NULL, receipt TEXT)"""


def _current(guard, epoch, seq):
    """Do not accept an obsolete result while a newer check is in flight."""
    if type(guard) is not str or not re.fullmatch("[a-f0-9]{64}", guard):
        return False
    path = Path("/tmp") / f"t3-guard-{os.getuid()}" / (guard + ".json")
    try:
        data = json.loads(path.read_text())
        return history.digest(data["nonce"]) == epoch and data["gate_seq8c"] == seq
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def admit(db, job, evidence):
    """Return whether this event may replace the latest witness in this transaction."""
    ident = job["id"]
    marker = evidence.get("order8c")
    if marker is None:
        # Legacy local manual results never supply a fresh native receipt.
        if any(
            k in evidence for k in ("receipt7", "suite8", "delta8", "static8", "amend8")
        ):
            return False
        if (
            not evidence.get("revision")
            and evidence.get("state", "unverified") == "unverified"
            and evidence.get("checks") in (None, "restricted")
        ):
            # Missing baseline or inaccessible guard. Never leave a pass active.
            return True
        return (
            not db.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='gate_order8c'"
            ).fetchone()
            or not db.execute(
                "SELECT 1 FROM gate_order8c WHERE job=?", (ident,)
            ).fetchone()
        )
    if type(marker) is not tuple or len(marker) != 9:
        return False
    identity, session, turn, attempt, provider, epoch, seq, guard, revision = marker
    if type(seq) is not int or not 1 <= seq < 2**63:
        return False
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    active = history.get(db, ident)
    keys = ("id", "session", "turn", "retries", "provider_retries")
    if not (
        (identity, session, turn, attempt, provider)
        == tuple(active[k] for k in keys)
        == tuple(job[k] for k in keys)
        and session
        and turn
        and revision
        and _current(guard, epoch, seq)
    ):
        return False
    db.execute(_ORDER)
    prior = db.execute(
        "SELECT turn,epoch,seq,receipt FROM gate_order8c WHERE job=?", (ident,)
    ).fetchone()
    signature = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, default=repr).encode()
    ).hexdigest()
    if prior and prior[0] == turn:
        if prior[1] != epoch or prior[2] > seq:
            return False
        if prior[2] == seq:
            if prior[3] and prior[3] != signature:
                # The producer could not have emitted two different answers.
                # Quarantine both. Only a fresh generation may resolve this.
                db.execute("UPDATE gate_order8c SET receipt=NULL WHERE job=?", (ident,))
                db.execute(
                    """UPDATE turn_evidence SET state='unverified',checks='stale',
                    review='missing' WHERE job=?""",
                    (ident,),
                )
                db.execute(
                    "UPDATE observation4 SET package_counts=NULL WHERE job=?", (ident,)
                )
                history.update(
                    db, ident, status="unverified", tests="unknown", review="unknown"
                )
            return False
    if revision != evidence.get("revision"):
        return False
    db.execute(
        "INSERT OR REPLACE INTO gate_order8c VALUES (?,?,?,?,?)",
        (ident, turn, epoch, seq, signature),
    )
    return True
