"""Reassess tagged turns from structured lifecycle evidence without issuing RPCs."""

import json
import sqlite3
import time
from threading import Lock


class Progress:
    """Only track successful, signed turn/start responses. Ignore untagged traffic."""

    def __init__(self):
        self.lock = Lock()
        self.pending = {}
        self.running = {}

    def submit(self, message, plan):
        with self.lock:
            self.prune()
            if len(self.pending) < 32:
                self.pending[message["id"]] = (
                    time.monotonic(),
                    message["params"]["threadId"],
                    plan,
                )

    def prune(self):
        now = time.monotonic()
        self.pending = {k: v for k, v in self.pending.items() if now - v[0] < 90}
        self.running = {k: v for k, v in self.running.items() if now - v[0] < 86400}

    def event(self, event):
        with self.lock:
            if "id" in event and "method" not in event:
                pending = self.pending.pop(event["id"], None)
                if pending and "result" in event and time.monotonic() - pending[0] < 90:
                    _, thread, plan = pending
                    turn = event["result"]["turn"]["id"]
                    if len(self.running) < 32:
                        self.running[thread, turn] = [
                            time.monotonic(),
                            plan,
                            set(),
                            False,
                            set(),
                        ]
                return
            params = event["params"]
            thread = params["threadId"]
            method = event["method"]
            if method == "turn/completed":
                key = thread, params["turn"]["id"]
                state = self.running.pop(key, None)
                if state:
                    import settle4

                    try:
                        settle4.schedule(thread, key[1], state[1])
                    except RuntimeError:
                        pass
                if state and not state[3] and params["turn"].get("status") == "failed":
                    return state[1], "turn_failed"
                return
            key = thread, params["turnId"]
            state = self.running.get(key)
            if not state:
                return
            if method == "item/completed":
                item = params["item"]
                if item["type"] != "commandExecution" or item.get("status") not in (
                    "failed",
                    "completed",
                ):
                    return
                ident = item.get("id")
                if not ident or ident in state[4] or len(state[4]) >= 4096:
                    return
                state[4].add(ident)
                if state[2] or item["status"] == "failed":
                    import journey

                    try:
                        journey.command(state[1], thread, key[1], item)
                    except (OSError, sqlite3.Error):
                        pass
                if item["status"] == "failed":
                    state[2].add(ident)
                    if len(state[2]) >= 2 and not state[3]:
                        state[3] = True
                        return state[1], "repeated_failures"
            elif not state[3] and method == "thread/tokenUsage/updated":
                usage = params["tokenUsage"]
                window = usage["modelContextWindow"]
                # Total over the thread is cumulative. Only last reflects context use.
                used = usage["last"]["inputTokens"]
                if (
                    type(used) == int
                    and type(window) == int
                    and window > 0
                    and used >= 0.80 * window
                ):
                    state[3] = True
                    return state[1], "context_pressure"

    def observe(self, line):
        if not (self.pending or self.running) or len(line) > 1024 * 1024:
            return
        if not (
            self.pending
            or any(
                x in line
                for x in (
                    b'"thread/tokenUsage/updated"',
                    b'"item/completed"',
                    b'"turn/completed"',
                )
            )
        ):
            return
        try:
            result = self.event(json.loads(line))
            if result:
                import journey
                import semshadow

                journey.signal(*result)
                semshadow.signal_plan(*result)
        except Exception:  # noqa: BLE001 - no provider errors are logged
            # Telemetry must not affect any message, including unknown future shapes.
            return
