"""Bounded Linux foreground checks. Only signal a group led by our unreaped child."""

import math
import os
import selectors
import signal
import subprocess
import threading
import time
from contextlib import contextmanager, suppress

DEFAULT_TIMEOUT = 3600
DRAIN = 0.3
GRACE = 0.25


def validate(timeout):
    if (
        type(timeout) not in (int, float)
        or not 0 < timeout <= 86400
        or not math.isfinite(timeout)
    ):
        raise ValueError("Check timeout must be positive and at most 86400 seconds.")


@contextmanager
def cancellation(event):
    """Defer signals during spawn and cleanup. Respect custom application handlers."""
    received = 0
    saved = {}

    def request(signum, frame):
        nonlocal received
        received = signum

    def reason():
        return received or (
            signal.SIGINT if event is not None and event.is_set() else 0
        )

    try:
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                old = signal.getsignal(sig)
                if old in (signal.SIG_DFL, signal.default_int_handler):
                    saved[sig] = signal.signal(sig, request)
        yield reason
    finally:
        for sig, old in saved.items():
            signal.signal(sig, old)


def _reap(proc):
    pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
    if pid:
        proc.returncode = os.waitstatus_to_exitcode(status)
        return usage
    return None


def _terminate(proc):
    # Don't reap the group leader until escalation. Its PID cannot be reused.
    with suppress(ProcessLookupError):
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError:
                # A nonstandard embedding may reap our child itself.
                return None
            os.killpg(proc.pid, sig)
            if sig == signal.SIGTERM:
                time.sleep(GRACE)
    end = time.monotonic() + 1
    while time.monotonic() < end:
        usage = _reap(proc)
        if usage is not None:
            return usage
        time.sleep(0.01)
    # A child in uninterruptible kernel sleep may outlive us and retain its lock.
    return None


def execute(cwd, argv, env, fds, timeout, cancel):
    validate(timeout)
    tail = b""
    truncated = False
    failure = None
    code = 0
    usage = None
    with cancellation(cancel) as reason, selectors.PollSelector() as selector:
        if reason():
            raise InterruptedError("Cancelled before dispatch")
        end = time.monotonic() + timeout
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=fds,
        )
        assert proc.stdout is not None
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            pipe_open = True
            eof_delay = 0.001
            drain_until = None
            while True:
                now = time.monotonic()
                signum = reason()
                if signum:
                    code, failure = 128 + signum, "cancelled"
                    break
                # The child may have finished while the last EOF poll slept.
                # Prefer actual wait status to an inferred timeout.
                if not pipe_open:
                    usage = _reap(proc)
                    if usage is not None:
                        rc = proc.returncode
                        assert rc is not None
                        code = rc if rc >= 0 else 128 - rc
                        break
                if now >= end:
                    code, failure = 124, "timeout"
                    break
                if not pipe_open:
                    time.sleep(min(eof_delay, end - now))
                    eof_delay = min(0.05, eof_delay * 2)
                    continue
                if drain_until is None:
                    if os.waitid(
                        os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT
                    ):
                        drain_until = now + DRAIN
                elif now >= drain_until:
                    code, failure = 125, "output_stalled"
                    break
                if selector.select(min(0.05, end - now)):
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        pipe_open = False
                    else:
                        tail += chunk
                        if len(tail) > 4096:
                            tail = tail[-4096:]
                            truncated = True
        finally:
            proc.stdout.close()
            if proc.returncode is None:
                usage = _terminate(proc)
    stats = {
        "exit_code": code,
        "cpu_seconds": round(usage.ru_utime + usage.ru_stime, 6) if usage else None,
        "max_rss_kib": usage.ru_maxrss if usage else None,
    }
    if failure:
        stats["failure"] = failure
        # Cancellation may split a sensitive line. Don't expose partial diagnostics.
        tail = b""
    return stats, tail.partition(b"\n")[2] if truncated else tail
