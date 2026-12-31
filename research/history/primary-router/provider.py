"""Small stdio filter for the T3 launcher. Only tagged root starts can narrow the sandbox."""

import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing

import capacity
import discovery
import routeplan
import semprogress


class WriteDenied(ValueError):
    """An explicit native denial supersedes a previously approved edit plan."""


CLI_MARKER = re.compile(r"^\[T3 route ([0-9a-f]{16})\]\n")


def prepare(message, active, progress=None):
    method = message.get("method")
    if method not in ("turn/start", "turn/steer"):
        return False
    params = message["params"]
    texts = [item["text"] for item in params["input"] if item.get("type") == "text"]
    text = "\n".join(texts)
    marker = routeplan.MARK.search(text)
    if not marker and routeplan.ANY_MARK.search(text):
        raise ValueError("Malformed route")
    cli = CLI_MARKER.match(text)
    if not marker and not cli:
        return False
    thread = params["threadId"]
    if method == "turn/steer" or thread in active:
        if marker:
            raise ValueError("Wait for idle")
        return False
    path = discovery.STATE / "history.sqlite"
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.4)
    ) as db:
        if marker:
            plan = routeplan.load(db, marker[1], text, thread, params.get("cwd"))
            if plan.get("orchestration", {}).get("review_actions"):
                import review8h

                if not db.in_transaction:
                    db.execute("BEGIN IMMEDIATE")
                if review8h.active(db, plan["plan_id"]) != len(
                    plan["orchestration"]["review_actions"]
                ):
                    raise WriteDenied("Review task is no longer active")
            if any(
                k.endswith("-luna")
                for k in [
                    plan["model"],
                    *(step["model"] for step in plan["team"]["steps"]),
                ]
            ):
                raise ValueError("Luna requires a task-only classifier")
            if not plan["read_only"] and plan.get("root8c"):
                cwd = params.get("cwd")
                roots = (params.get("sandboxPolicy") or {}).get("writableRoots")
                if not cwd or (
                    roots is not None
                    and (
                        not isinstance(roots, list)
                        or any(root != cwd for root in roots)
                    )
                ):
                    raise WriteDenied("Unknown workspace or different writable roots.")
            if not plan["read_only"] and (
                (params.get("sandboxPolicy") or {}).get("type")
                not in {"workspaceWrite", "dangerFullAccess"}
                or (
                    params.get("cwd")
                    and capacity.read_only_mount(params["cwd"]) is not False
                )
            ):
                raise WriteDenied(
                    "Sandbox is read-only. Requested changes have not been made."
                )
            # Do not silently fight an explicit picker or collaboration-mode override.
            settings = (params.get("collaborationMode") or {}).get("settings") or {}
            for key, alt in (("model", "model"), ("effort", "reasoning_effort")):
                if params.get(key) not in (None, plan[key]) or settings.get(
                    alt
                ) not in (None, plan[key]):
                    raise ValueError("Different selection")
                params[key] = plan[key]
            read = plan["read_only"]
            routeplan.claim(db, marker[1], thread)
            if plan.get("orchestration", {}).get("review_actions"):
                import history

                db.execute(
                    "UPDATE reviews8h SET session=? WHERE current_plan=? AND session=''",
                    (history.digest(thread), plan["plan_id"]),
                )
            db.commit()
        else:
            assert cli is not None
            row = db.execute(
                """SELECT writable FROM jobs WHERE id=? AND origin='launcher'
                AND status IN ('starting','running','recovering')""",
                (cli[1],),
            ).fetchone()
            if row is None:
                return False
            read = not row[0]
    if read:
        sandbox = params.get("sandboxPolicy") or {}
        if sandbox.get("type") not in (
            "workspaceWrite",
            "dangerFullAccess",
            "readOnly",
        ):
            raise ValueError("Unknown sandbox")
        params.update(
            sandboxPolicy={"type": "readOnly", "networkAccess": False},
            approvalPolicy="never",
        )
    if marker and progress is not None:
        try:
            progress.submit(message, marker[1])
        except Exception:  # noqa: BLE001 - optional observer cannot reject a valid turn
            return True
    return True


def relay(argv):
    """Relay one server using inherited stderr. No transcript or second provider connection."""
    child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert child.stdin is not None and child.stdout is not None
    lock = threading.Lock()
    active = {}
    progress = semprogress.Progress()
    incoming = child.stdin
    shutdown = threading.Event()

    def reap():
        shutdown.wait()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()

    def emit(line):
        with lock:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    def inputs():
        # Own a separate unbuffered descriptor, so a stopped server never waits on sys.stdin's lock.
        try:
            with os.fdopen(os.dup(0), "rb") as stream, incoming as dest:
                for line in stream:
                    if b"[T3 Route v2 " in line or b"[T3 route " in line:
                        message = None
                        try:
                            message = json.loads(line)
                            if prepare(message, active, progress):
                                line = (
                                    json.dumps(
                                        message,
                                        ensure_ascii=False,
                                        separators=(",", ":"),
                                    ).encode()
                                    + b"\n"
                                )
                        except Exception as exc:  # noqa: BLE001 - reject without echoing private input
                            if isinstance(message, dict) and "id" in message:
                                emit(
                                    json.dumps(
                                        {
                                            "id": message["id"],
                                            "error": {
                                                "code": -32602,
                                                "message": str(exc)
                                                if isinstance(exc, WriteDenied)
                                                else "Route unavailable or changed. Wait for idle and refresh the draft.",
                                            },
                                        }
                                    ).encode()
                                    + b"\n"
                                )
                            continue
                    dest.write(line)
                    dest.flush()
        except OSError:
            return
        finally:
            shutdown.set()

    def forward(signum, _):
        child.send_signal(signum)
        shutdown.set()

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, forward)
    threading.Thread(target=reap, daemon=True).start()
    threading.Thread(target=inputs, daemon=True).start()
    try:
        for line in child.stdout:
            if b'"account/rateLimits/updated"' in line:
                try:
                    discovery.observe_quota(json.loads(line))
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    pass
            if b'"turn/started"' in line or b'"turn/completed"' in line:
                try:
                    event = json.loads(line)
                    params = event["params"]
                    thread = params["threadId"]
                    turn = params["turn"]["id"]
                    if event["method"] == "turn/started":
                        active[thread] = turn
                    elif (
                        event["method"] == "turn/completed"
                        and active.get(thread) == turn
                    ):
                        active.pop(thread, None)
                except (KeyError, ValueError, TypeError):
                    pass
            emit(line)
            progress.observe(line)
    finally:
        shutdown.set()
        child.stdout.close()
    return child.wait()
