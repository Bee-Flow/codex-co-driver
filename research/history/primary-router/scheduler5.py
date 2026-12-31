"""Cooperative foreground admission. Kernel-held tickets, no PID signalling or daemon."""

import fcntl
import hashlib
import json
import math
import os
import secrets
import stat
import time
from contextlib import ExitStack, contextmanager

import capacity
import discovery

LIMIT = 4
AGE = 4.0


def _directory(create=True):
    root = discovery.STATE / "queue5"
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = root.stat()
    if (
        not stat.S_ISDIR(st.st_mode)
        or root.is_symlink()
        or st.st_uid != os.getuid()
        or st.st_mode & 0o077
    ):
        raise ValueError("Invalid local queue")
    return root


def _acquire(stream, kind):
    try:
        fcntl.flock(stream, kind | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _open(path, *, create=False):
    flags = os.O_NONBLOCK | os.O_NOFOLLOW
    flags |= (os.O_WRONLY | os.O_CREAT | os.O_APPEND) if create else os.O_RDONLY
    fd = os.open(path, flags, 0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError("Invalid local queue file")
    return os.fdopen(fd, "a" if create else "r")


@contextmanager
def lock(path, deadline, kind=fcntl.LOCK_EX, *, readonly=False, cancel=None):
    with _open(path, create=not readonly) as stream:
        delay = 0.001
        while not _acquire(stream, kind):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Local queue unavailable")
            pause = min(delay, remaining)
            if cancel is None:
                time.sleep(pause)
            elif cancel.wait(pause):
                raise InterruptedError("Cancelled while waiting for lock")
            delay = min(delay * 2, 0.025)
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Cancelled while waiting for lock")
        yield stream


def _list(folder, now, *, cleanup=False):
    rows = []
    stale = 0
    for path in folder.glob("*.ticket"):
        with _open(path) as f:
            if _acquire(f, fcntl.LOCK_SH):
                stale += 1
                if cleanup:
                    path.unlink()
                continue
            try:
                if os.fstat(f.fileno()).st_size > 65536:
                    raise ValueError
                row = json.load(f)
                if (
                    not isinstance(row, dict)
                    or row["id"] != path.stem
                    or not isinstance(row["task"], str)
                    or not isinstance(row["project"], str)
                    or not isinstance(row["watch"], bool)
                    or not isinstance(row["interactive"], bool)
                    or not isinstance(row["cpus"], list)
                    or not isinstance(row["allowed"], list)
                    or not all(type(c) is int and c >= 0 for c in row["allowed"])
                    or not all(
                        type(c) is int and c in row["allowed"] for c in row["cpus"]
                    )
                    or not math.isfinite(row["deadline"])
                    or not math.isfinite(row["start"])
                ):
                    raise ValueError
            except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
                raise ValueError("Invalid active local queue ticket") from None
            if row["cpus"] or now < row["deadline"]:
                rows.append(row)
            else:
                stale += 1
    return rows, stale


def _snapshot(timeout):
    try:
        folder = _directory(False)
        with lock(
            folder / "mutex", time.monotonic() + timeout, fcntl.LOCK_SH, readonly=True
        ):
            return _list(folder, time.monotonic())
    except FileNotFoundError:
        # A first admission creates the mutex before publishing its ticket.
        folder = discovery.STATE / "queue5"
        if any(folder.glob("*.ticket")):
            raise ValueError("Missing local queue mutex") from None
        return [], 0


def summary():
    """Observe aggregate pressure without creating files or reaping tickets."""
    rows, stale = _snapshot(0.1)
    now = time.monotonic()
    running = [r for r in rows if r["cpus"]]
    return {
        "running": len(running),
        "stale": stale,
        "waiting": len(rows) - len(running),
        "reserved_cpus": sum(len(r["cpus"]) for r in running),
        "projects": len({r["project"] for r in rows}),
        "duplicates": len(rows) - len({r["task"] for r in rows}),
        "oldest_wait_s": round(
            max((now - r["start"] for r in rows if not r["cpus"]), default=0), 3
        ),
    }


def select(rows, me, now, cap, cores):
    live = [r for r in rows if r["cpus"]]
    owners = {r["project"] for r in live}
    active = {c for r in live for c in r["cpus"]}
    space = min(LIMIT, cap) - sum(len(r["cpus"]) for r in live)
    if space <= 0 or (live and (me["watch"] or any(r["watch"] for r in live))):
        return []

    def priority(r):
        return (r["start"] - (AGE if r["interactive"] else 0), r["id"])

    # Oldest eligible project first. Give interactive checks a bounded head start.
    eligible = [
        r
        for r in rows
        if not r["cpus"]
        and r["project"] not in owners
        and now < r["deadline"]
        and any(c not in active for c in r["allowed"])
    ]
    if not eligible or min(eligible, key=priority)["id"] != me["id"]:
        return []
    available = [c for c in me["allowed"] if c not in active]
    # Stable CPU IDs to keep deterministic check keys valid. Prefer the less busy
    # pair on an interactive machine, without oversubscribing overlapping masks.
    available.sort(key=lambda c: (int(cores.get(str(c), 0) or 0) // 25, c))
    return sorted(available[: min(space, me["want"])])


def disk(cwd, fresh=None):
    status = (capacity.preflight(cwd) if fresh is None else fresh).get(
        "status", "unknown"
    )
    if status not in ("ok", "watch"):
        raise ValueError(
            f"Disk preflight {status}. Defer heavy writes. Check free space and Btrfs metadata."
        )
    return status


@contextmanager
def lease(
    root,
    task,
    *,
    interactive=False,
    timeout=90,
    want=2,
    light=False,
    lookup=False,
    cancel=None,
):
    """Same workspace serializes even across subdirectories. Never steal live work."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Invalid admission timeout")
    folder = _directory()
    started = time.monotonic()
    deadline = started + timeout
    ticket = folder / (secrets.token_hex(16) + ".ticket")
    project = hashlib.sha256(os.fsencode(root.resolve())).hexdigest()
    allowed = sorted(os.sched_getaffinity(0))
    me = {
        "project": project,
        "id": ticket.stem,
        "task": task,
        "start": started,
        "deadline": deadline,
        "interactive": interactive,
        "cpus": [],
        "allowed": allowed,
        "want": min(want, LIMIT),
        "watch": False,
    }

    def write(f):
        f.seek(0)
        json.dump(me, f)
        f.truncate()
        f.flush()

    with ExitStack() as stack:
        with lock(folder / "mutex", deadline, cancel=cancel):
            f = stack.enter_context(ticket.open("x+"))
            fcntl.flock(f, fcntl.LOCK_EX)
            write(f)
        try:
            last = None
            duplicate = False
            last_count = None
            delay = 0.008
            while True:
                now = time.monotonic()
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Cancelled while waiting")
                if now >= deadline:
                    raise TimeoutError(
                        "Capacity wait expired. No existing job was interrupted."
                    )
                if last is None or now - last >= 4:
                    fresh = (
                        None
                        if light or lookup
                        else capacity.preflight(root, min(2, deadline - now))
                    )
                    status = "ok" if light or lookup else disk(root, fresh)
                    host = capacity.resources(root, disk=fresh)
                    if light or lookup:
                        status = host["disk"]["status"]
                    if status == "critical":
                        raise ValueError("Critical disk pressure")
                    me["watch"] = status != "ok"
                    cap = capacity.width(
                        dict(
                            host,
                            logical_cpus=host.get("host_cpus") or os.cpu_count() or 1,
                        ),
                        LIMIT,
                        False,
                        "auto",
                        False,
                    )
                    if me["watch"]:
                        cap = 1
                    last = now
                with lock(folder / "mutex", deadline, cancel=cancel):
                    now = time.monotonic()
                    rows, _ = _list(folder, now, cleanup=True)
                    duplicate |= any(
                        r["task"] == task and r["id"] != me["id"] for r in rows
                    )
                    me["cpus"] = select(
                        rows, me, now, cap, host.get("core_busy_pct", {})
                    )
                    if me["cpus"]:
                        legacy = None
                        if not light:
                            legacy = _open(
                                discovery.HERE.parent / "heavy.lock", create=True
                            )
                            if not _acquire(legacy, fcntl.LOCK_SH):
                                legacy.close()
                                me["cpus"] = []
                            else:
                                stack.enter_context(legacy)
                        if me["cpus"]:
                            write(f)
                            break
                    # A directory change is a wakeup hint only. Avoid reading
                    # every ticket for each duplicate while its owner is active.
                    short = duplicate and lookup and now - started < 1
                    stamp = folder.stat().st_mtime_ns if short else None
                if last_count != len(rows):
                    delay = 0.008
                    last_count = len(rows)
                wake = min(deadline, time.monotonic() + delay)
                while (remaining := wake - time.monotonic()) > 0:
                    pause = min(0.004, remaining) if short else remaining
                    if cancel is None:
                        time.sleep(pause)
                    elif cancel.wait(pause):
                        raise InterruptedError("Cancelled while waiting")
                    if short and folder.stat().st_mtime_ns != stamp:
                        break
                delay = min(0.12, delay * 1.6)
            if not light and not lookup and time.monotonic() - last > 0.5:
                status = disk(
                    root,
                    capacity.preflight(
                        root, max(0.001, min(2, deadline - time.monotonic()))
                    ),
                )
                if status == "watch" and not me["watch"]:
                    raise ValueError("Disk pressure changed during admission")
            fds = (f.fileno(),) if legacy is None else (f.fileno(), legacy.fileno())
            if time.monotonic() >= deadline:
                raise TimeoutError("Admission expired during preflight")
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Cancelled during admission")
            yield {
                "cpus": me["cpus"],
                "fds": fds,
                "watch": me["watch"],
                "wait_s": round(time.monotonic() - started, 6),
                "duplicate": duplicate,
            }
        finally:
            # Close last. A surviving foreground child may still hold the kernel
            # lock after cancellation. Leave such tickets visible until it exits.
            stack.close()
            # A killed descendant can still be releasing inherited descriptors.
            # Wait briefly outside the queue mutex, never take its lock away.
            try:
                with _open(ticket) as probe:
                    stop = time.monotonic() + 0.05
                    while not _acquire(probe, fcntl.LOCK_SH):
                        if time.monotonic() >= stop:
                            break
                        time.sleep(0.002)
                    else:
                        with lock(folder / "mutex", time.monotonic() + 0.2):
                            if os.path.samestat(
                                os.fstat(probe.fileno()), ticket.lstat()
                            ):
                                ticket.unlink()
            except OSError:
                pass


def restrict(host):
    """Managed CPU work can reduce optional native parallelism, never increase it."""
    folder = discovery.STATE / "queue5"
    try:
        if not folder.is_dir() or not any(folder.glob("*.ticket")):
            return host
        current, _ = _snapshot(0.025)
        occupied = sum(len(row["cpus"]) for row in current)
        host["adaptive_limit"] = min(
            host.get("adaptive_limit", LIMIT), max(1, LIMIT - occupied)
        )
    except (OSError, ValueError, TypeError, KeyError):
        host["adaptive_limit"] = 1
    return host
