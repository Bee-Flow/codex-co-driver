"""Cooperative foreground admission. Kernel-held tickets, no PID signalling or daemon."""

import fcntl
import hashlib
import json
import os
import secrets
import time
from contextlib import ExitStack, contextmanager

import capacity
import discovery

LIMIT = 4
AGE = 4.0


def _directory():
    root = discovery.STATE / "queue5"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = root.stat()
    if root.is_symlink() or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("Invalid local queue")
    return root


def _acquire(stream, kind):
    try:
        fcntl.flock(stream, kind | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


@contextmanager
def lock(path, deadline, kind=fcntl.LOCK_EX):
    with path.open("a") as stream:
        while not _acquire(stream, kind):
            if time.monotonic() >= deadline:
                raise TimeoutError("Local queue unavailable")
            time.sleep(0.025)
        yield stream


def _list(folder, now):
    rows = []
    for path in folder.glob("*.ticket"):
        with path.open("r") as f:
            if _acquire(f, fcntl.LOCK_EX):
                path.unlink()
                continue
            row = json.load(f)
            if row["cpus"] or now < row["deadline"]:
                rows.append(row)
    return rows


def summary():
    folder = _directory()
    with lock(folder / "mutex", time.monotonic() + 1):
        now = time.monotonic()
        rows = _list(folder, now)
    running = [r for r in rows if r["cpus"]]
    return {
        "running": len(running),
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
    root, task, *, interactive=False, timeout=90, want=2, light=False, lookup=False
):
    """Same workspace serializes even across subdirectories. Never steal live work."""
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
        with lock(folder / "mutex", deadline):
            f = stack.enter_context(ticket.open("x+"))
            fcntl.flock(f, fcntl.LOCK_EX)
            write(f)
        try:
            last = None
            duplicate = False
            while True:
                now = time.monotonic()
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
                with lock(folder / "mutex", deadline):
                    now = time.monotonic()
                    rows = _list(folder, now)
                    duplicate |= any(
                        r["task"] == task and r["id"] != me["id"] for r in rows
                    )
                    me["cpus"] = select(
                        rows, me, now, cap, host.get("core_busy_pct", {})
                    )
                    if me["cpus"]:
                        legacy = None
                        if not light:
                            legacy = (discovery.HERE.parent / "heavy.lock").open("a")
                            if not _acquire(legacy, fcntl.LOCK_SH):
                                legacy.close()
                                me["cpus"] = []
                            else:
                                stack.enter_context(legacy)
                        if me["cpus"]:
                            write(f)
                            break
                time.sleep(min(0.12, 0.025 + (time.monotonic() - started) * 0.04))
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
            try:
                with (
                    lock(folder / "mutex", time.monotonic() + 0.2),
                    ticket.open("r") as f,
                ):
                    if _acquire(f, fcntl.LOCK_EX):
                        ticket.unlink()
            except OSError:
                pass


def restrict(host):
    """Managed CPU work can reduce optional native parallelism, never increase it."""
    folder = discovery.STATE / "queue5"
    try:
        if not folder.is_dir() or not any(folder.glob("*.ticket")):
            return host
        now = time.monotonic()
        with lock(folder / "mutex", now + 0.025):
            current = _list(folder, now)
        occupied = sum(len(row["cpus"]) for row in current)
        host["adaptive_limit"] = min(
            host.get("adaptive_limit", LIMIT), max(1, LIMIT - occupied)
        )
    except (OSError, ValueError, TypeError, KeyError):
        host["adaptive_limit"] = 1
    return host
