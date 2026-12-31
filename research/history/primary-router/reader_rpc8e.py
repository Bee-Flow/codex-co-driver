"""One private pilot session. No live instance is attached to the router by default."""

import copy
import json
import threading
import time

import advice5
import reading8e


class Reader:
    """Short, bounded cache per server. Never store plans or permission decisions."""

    def __init__(self, server, guard):
        self.server = server
        self.guard = guard
        self.lock = threading.Lock()
        self.recent = {}
        self.issued = set()

    def ask(self, text, model=None):
        model = model or self.server.model
        scope = advice5.scope.get()
        if (
            not scope
            or not text.strip()
            or len(text.encode()) > 1600
            or model != self.server.model
        ):
            raise ValueError("unscoped")
        key = (scope, model, advice5.epoch(model))
        with self.lock:
            if key in self.issued:
                cached = self.recent.get(key)
                if cached and 0 <= time.monotonic() - cached[0] < 75:
                    return copy.deepcopy(cached[1]), {
                        "reused": True,
                        "ms": 0,
                        "model": model,
                        "effort": "low",
                    }
                raise RuntimeError("expired or failed")
            if len(self.issued) >= 16:
                raise RuntimeError("session full")
            self.issued.add(key)
            self.guard()
            answer, metrics = self.server.one(
                reading8e.PREFIX,
                json.dumps({"message": text}, ensure_ascii=False),
                timeout=18,
                schema=reading8e.SCHEMA,
            )
            if (
                key[2] != advice5.epoch(model)
                or metrics.get("model") != model
                or metrics.get("effort") != "low"
                or not 0 <= metrics["ms"] <= 18000
                or not isinstance(answer, dict)
                or answer.get("version") != reading8e.VERSION
            ):
                raise ValueError("unbound response")
            self.recent[key] = (time.monotonic(), copy.deepcopy(answer))
            return answer, metrics
