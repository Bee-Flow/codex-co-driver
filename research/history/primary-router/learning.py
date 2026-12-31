"""Private, local inputs for the intent challenger. No prompt or transcript queries."""

import hashlib
import json
import os
import sqlite3
import stat
import time
import unicodedata
from contextlib import closing
from pathlib import Path

from semantic import tokens

HISTORY = Path.home() / ".local/state/t3-router/history.sqlite"
INTERVAL = 7 * 86400


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_private(path):
    if path.resolve() != path.absolute():
        raise ValueError("Curated paths must not use symbolic links")
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        info = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
            or not 1 <= info.st_size <= 1048576
        ):
            raise ValueError("Expected private, nonempty curated file up to one MiB")
        data = f.read(info.st_size + 1)
        if len(data) != info.st_size:
            raise ValueError("Curated input changed during read")
        return data


def reports(path):
    """Expose just an opaque reference and a known category, newest first."""
    import ml_runtime

    result = {}
    with closing(
        sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
    ) as db:
        for job, category in db.execute(
            """SELECT r.job,j.category FROM route_outcomes r JOIN jobs j ON j.id=r.job
               WHERE r.routing_error=1 AND j.origin='prompt' ORDER BY j.created DESC"""
        ):
            ref = digest(("wrong-route/" + job).encode())[:24]
            result[ref] = category if category in ml_runtime.LABELS else "unknown"
    return result


def inputs(augment, evaluate, corrections, history, periodic):
    if periodic:
        evaluate = augment.with_name("validation.tsv")
        corrections = augment.with_name("corrections.tsv")
        if not evaluate.exists():
            evaluate = None
        if not corrections.exists():
            corrections = None
    train = read_private(augment) if augment else b""
    review = read_private(corrections) if corrections else b""
    flags = reports(history) if review else {}
    validation = read_private(evaluate) if evaluate else b""
    # Clearing a flag withdraws that row from subsequent training. New reports
    # without explicit annotations do not by themselves trigger training.
    refs = [row.split(b"\t")[0].decode() for row in review.splitlines()]
    eligible = sorted(set(refs) & flags.keys())
    key = digest(json.dumps([digest(train), digest(review), eligible]).encode())
    return train, review, set(eligible), validation, key


def changed(previous, batch):
    _, _, _, validation, key = batch
    return key != previous.get("source") or (
        bool(validation) and digest(validation) != previous.get("last_validation")
    )


def due(previous):
    return time.time() - previous.get("trained", 0) >= INTERVAL


def fingerprints(rows):
    result = set()
    for _, _, text in rows:
        normalized = " ".join(tokens(unicodedata.normalize("NFKC", text)))
        value = digest(normalized.encode())
        if not normalized or value in result:
            raise ValueError("Empty or duplicate normalized text")
        result.add(value)
    return result


def reservation(directory, previous, rows, validation):
    """Reserve evaluation examples before scoring, even if publishing later fails."""
    path = directory / "learning.json"
    if previous.get("ledger") or path.exists():
        ledger = json.loads(path.read_bytes())
        trained, spent = set(ledger["training"]), set(ledger["evaluation"])
    else:
        trained, spent = set(), set()
    extra = fingerprints(rows)
    check = fingerprints(validation)
    if extra & spent or check & (extra | trained | spent):
        raise ValueError("Previously used or overlapping evaluation examples")
    return path, json.dumps(
        {"training": sorted(trained | extra), "evaluation": sorted(spent | check)}
    ).encode()
