"""One explicit task-only opinion. No permission, assignment or sandbox authority."""

import atexit
import hashlib
import re
import threading
import time
from contextlib import ExitStack

import history
import luna_rpc
import routeplan
import routing
import strategy3
import understanding

EMPTY = hashlib.sha256(b"[]").hexdigest()
# Conservative exclusions, not a guarantee of automated redaction. Always opt in.
SENSITIVE = re.compile(
    r"(?i)(?:(?<![a-z0-9])(?:secret|password|passphrase|wachtwoord|bearer|auth(?:orization)?|api[-_ ]?key|token|cookie|credentials?)(?![a-z0-9])"
    r"|://|[\\/]|\w+\s*=\s*\S|\S+@\S+|(?:^|\s)(?:/|~/|[a-z]:\\)|-----BEGIN|[\w+./=-]{34,}|\x00)"
)


class Worker:
    """One anonymous Codex transport per viewer, never reuse a thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.stack = ExitStack()
        self.timer = None

    def close(self, generation=None):
        with self.lock:
            if generation is not None and generation is not self.timer:
                return
            if self.timer:
                self.timer.cancel()
            self.timer = None
            self.process = None
            self.stack.close()

    def ask(self, task):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Busy")
        try:
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if self.process is None:
                self.process = self.stack.enter_context(luna_rpc.app(timeout=9))
            answer, metrics = self.process.classify(task, timeout=18)
            timer = threading.Timer(12, lambda: self.close(timer))
            timer.daemon = True
            self.timer = timer
            timer.start()
            return answer, metrics
        except Exception:
            self.process = None
            self.stack.close()
            raise
        finally:
            self.lock.release()


worker = Worker()
atexit.register(worker.close)


def eligible_text(data):
    if (
        data.get("image")
        or data.get("truncated")
        or data.get("attachments") != EMPTY
        or data.get("digest") != hashlib.sha256(data["text"].encode()).hexdigest()
    ):
        return ""
    text = understanding.clean(data["text"])
    if (
        not text
        or SENSITIVE.search(text)
        or re.search(r"[`<>]|(?:^|\n)\s*(?:#|> )", data["text"])
    ):
        return ""
    return text


def adoption(data, cwd, catalog, context, mode):
    token = data.get("adopt")
    if (
        not isinstance(token, str)
        or not re.fullmatch("[0-9a-f]{32}", token)
        or data.get("luna") is not True
    ):
        raise ValueError("Invalid choice")
    record = routeplan.take(token)
    if not record:
        raise ValueError("Unknown draft")
    born, sig, plan, root, models, _, before = record
    if (
        time.monotonic() - born > 90
        or root != history.digest(str(cwd))
        or before != context
        or models != routeplan.fingerprint(catalog)
        or plan["mode"] != mode
        or sig != routeplan.fingerprint({k: v for k, v in data.items() if k != "adopt"})
        or not plan["insight"].get("can_apply")
        or not eligible_text(data)
    ):
        raise ValueError("Changed draft")
    return plan


def packages(graph):
    return [
        {
            k: p[k]
            for k in (
                "id",
                "needs",
                "owner",
                "expertise",
                "model",
                "effort",
                "acceptance",
                "verify",
                "write",
                "priority",
            )
        }
        for p in graph["packages"]
    ]


def annotate(plan, data, catalog, earlier=None):
    text = eligible_text(data)
    graph = plan["orchestration"]
    info = {
        "packages": packages(graph),
        "confidence": plan["confidence"],
        "can_ask": False,
        "can_apply": False,
        "flags": [],
        "source": "local",
        "hint": "",
        "reason": ", ".join(strategy3.reason_level(plan))
        or f"{plan['category']}, {plan['risk']} risk",
    }
    plan["insight"] = info
    if earlier:
        choice = earlier["insight"]["suggestion"]
        if (
            any(
                earlier[k] != plan[k]
                for k in (
                    "permission",
                    "solo",
                    "restricted",
                    "category",
                    "risk",
                    "budget_low",
                    "scope",
                    "parallelism",
                )
            )
            or earlier["team"]["steps"] != plan["team"]["steps"]
            or plan["model"] != choice["model"]
            or plan["effort"] != choice["effort"]
        ):
            raise ValueError("Selection changed")
        info.update(
            source="manual",
            suggestion=choice,
            status="Lead updated. Edit consent is separate.",
            reason="Your explicit selection after a second opinion.",
        )
        return
    if not text:
        info.update(
            flags=["context"],
            hint="Only short standalone task text is eligible for a second opinion.",
        )
        return
    try:
        fast, audit = strategy3.local(plan, text)
        gate = strategy3.gate(plan, audit)
        info.update(flags=audit["flags"], confidence=audit["intent"]["prob"])
        host = plan["resources"]
        if (
            gate != "consult"
            or host.get("active_lanes") is None
            or host["active_lanes"] >= 4
            or plan.get("visual")
        ):
            return
        luna_rpc.current()
        info["can_ask"] = True
        if data.get("luna") is not True:
            return
        info["can_ask"] = False
        obs, metrics = worker.ask(text)
        work = {k: obs.pop(k) for k in ("work", "expertise")}
        available = [routing.family_of(k) for k in routing.candidates(catalog)]
        proposed = strategy3.choose(plan, audit, fast, obs, available)
        model, effort = strategy3.lead(plan, proposed, catalog)
        suggestion = dict(proposed, model=model, effort=effort, **work)
        can_apply = (model, effort) != (plan["model"], plan["effort"])
        info.update(
            source="luna_low",
            suggestion=suggestion,
            can_apply=can_apply,
            status="Advice only. Permissions and assignments stay fixed.",
            usage=metrics["tokens"],
            duration_ms=metrics["ms"],
        )
        if proposed["execute"] != strategy3.labels(plan)["execute"]:
            info["hint"] = (
                "The requested action is uncertain. Clarify the task before sending. Permissions have not changed."
            )
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        RuntimeError,
        KeyError,
        IndexError,
    ):
        info.update(
            status="No isolated opinion available. Local route retained.",
            can_ask=False,
            can_apply=False,
        )
