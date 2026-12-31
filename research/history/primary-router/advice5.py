"""Coalesce concurrent *classification* calls, never plans or authorization."""

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import time
from contextlib import suppress
from contextvars import ContextVar
from pathlib import Path

import discovery
import luna_rpc
import telemetry
import understanding

# Context for invalidation only. It never goes to the adviser.
scope = ContextVar("opinion_scope", default="")
SLOTS = Path("/dev/shm") / f"t3-opinions-{os.getuid()}"
WAIT = 27.5


def _identity(path):
    try:
        info = path.stat()
        return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_size
    except FileNotFoundError:
        return None


def epoch(model):
    # The isolated App Server runs with fixed environment, no local repository,
    # and no user configuration. Track changes to its effective inputs by stat.
    paths = (
        discovery.HOME / ".codex/auth.json",
        discovery.HOME / ".local/bin/codex",
        luna_rpc.executable(discovery.HOME, strict=False),
        discovery.STATE / "models.json",
        Path("/etc/codex"),
        Path("/etc/codex/requirements.toml"),
        Path("/etc/codex/managed_config.toml"),
        Path("/usr/bin/bwrap"),
    )
    inputs = (
        luna_rpc.VERSION,
        model,
        luna_rpc.instructions(),
        luna_rpc.SCHEMA,
        [_identity(path) for path in paths],
    )
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).digest()


def throttled():
    """Inspect only a bounded recent tail. Missing counters preserve prior policy."""
    try:
        with telemetry.projections() as db:
            return bool(
                db.execute(
                    """SELECT EXISTS(SELECT 1 FROM orchestration_v2_projection_turn_items
                    WHERE rowid IN (SELECT rowid FROM orchestration_v2_projection_turn_items
                    ORDER BY rowid DESC LIMIT 64)
                    AND type='error' AND updated_at >= ?
                    AND instr(payload_json,'429 Too Many Requests') > 0)""",
                    (telemetry.since(time.time() - 45),),
                ).fetchone()[0]
            )
    except (OSError, sqlite3.Error):
        return False


def validated(answer):
    """Only share the closed schema, including the original six percentages."""
    scores = answer["scores"]
    if set(scores) != set(understanding.FIELDS):
        raise ValueError("Invalid scores")
    values = []
    for field in understanding.FIELDS:
        p = scores[field]
        if type(p) not in (int, float) or not 0 <= p <= 1 or round(100 * p) / 100 != p:
            raise ValueError("Invalid confidence")
        values.append(round(100 * p))
    return luna_rpc.parse(dict(answer, scores=values))


def _slot(key):
    # Only a bucket number is named. Crashed owners leave at most empty slots.
    SLOTS.mkdir(mode=0o700, exist_ok=True)
    directory = SLOTS.lstat()
    if (
        not stat.S_ISDIR(directory.st_mode)
        or directory.st_uid != os.getuid()
        or directory.st_mode & 0o077
    ):
        raise OSError("Unavailable rendezvous")
    path = SLOTS / key[:2].hex()
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    file = os.fdopen(fd, "r+b", buffering=0)
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or info.st_nlink > 1
        or (info.st_nlink and info.st_size)
    ):
        file.close()
        raise OSError("Invalid slot")
    return file, path


def share(key, compute):
    """Wait only for an in-flight call. A follower never retries a failed RPC."""
    try:
        file, path = _slot(key)
    except OSError:
        return compute()
    with file:
        started = time.monotonic()
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            delay = 0.002
            while True:
                if time.monotonic() - started > WAIT:
                    raise TimeoutError("Adviser busy")
                time.sleep(delay)
                delay = min(delay * 2, 0.025)
                try:
                    fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    continue
            if os.fstat(file.fileno()).st_nlink:
                raise RuntimeError("Interrupted opinion")
        if not os.fstat(file.fileno()).st_nlink:
            raw = file.read(4096)
            if not raw.startswith(key):
                raise RuntimeError("No matching opinion")
            labels = validated(json.loads(raw[len(key) :]))
            return labels, {
                "reused": True,
                "ms": round((time.monotonic() - started) * 1000, 1),
                "tokens": {},
            }
        try:
            answer, metrics = compute()
        finally:
            # Unlink before writing any data. Only already-open descriptors can
            # receive the result, even if the owner subsequently crashes.
            if path.lstat().st_ino != os.fstat(file.fileno()).st_ino:
                raise RuntimeError("Slot changed")
            path.unlink()
        if not os.fstat(file.fileno()).st_nlink:
            with suppress(OSError):
                file.write(key + json.dumps(answer).encode())
        return answer, metrics
