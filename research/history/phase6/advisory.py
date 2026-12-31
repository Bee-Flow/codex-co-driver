"""One explicit task-only opinion. No permission, assignment or sandbox authority."""

import atexit
import hashlib
import re
import threading
import time
from contextlib import ExitStack
from copy import deepcopy

import advice5
import decision4
import history
import luna_rpc
import orchestra
import routeplan
import routing
import semantic6
import strategy3
import understanding

EMPTY = hashlib.sha256(b"[]").hexdigest()
# These exclusions reduce accidental disclosure. Manual mode skips automatic advice.
SENSITIVE = re.compile(
    r"(?i)(?:(?<![a-z0-9])(?:secrets?|geheim(?:en)?|toegangscode|passcode|pincode|sleutel|password|passphrase|wachtwoord|bearer|auth(?:orization)?|api[-_ ]?key|token|cookie|credentials?)(?![a-z0-9])"
    r"|://|[\\/]|\w+\s*=\s*\S|\S+@\S+|(?:^|\s)(?:/|~/|[a-z]:\\)|-----BEGIN|[\w+./=-]{34,}|\x00)"
)


class Worker:
    """One anonymous Codex transport per viewer, never reuse a thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.stack = ExitStack()
        self.timer = None
        self.recent = {}
        self.cache_lock = threading.Lock()
        self.epoch = None

    def close(self, generation=None):
        with self.lock:
            if generation is not None and generation is not self.timer:
                return
            if self.timer:
                self.timer.cancel()
            self.timer = None
            self.process = None
            self.stack.close()

    def ask(self, task, model=luna_rpc.LUNA):
        epoch = advice5.epoch(model)
        key = hashlib.sha256(
            epoch + advice5.scope.get().encode() + b"\0" + task.encode()
        ).digest()
        with self.cache_lock:
            now = time.monotonic()
            self.recent = {k: v for k, v in self.recent.items() if 0 <= now - v[0] < 75}
            if key in self.recent:
                return deepcopy(self.recent[key][1]), {
                    "ms": 0,
                    "tokens": {},
                    "reused": True,
                }

        def store(result):
            if epoch != advice5.epoch(model):
                raise RuntimeError("Adviser configuration changed")
            with self.cache_lock:
                if key not in self.recent and len(self.recent) >= 16:
                    self.recent.pop(next(iter(self.recent)))
                self.recent[key] = (time.monotonic(), deepcopy(result[0]))
            return result

        def compute():
            # A previous owner may have completed while this request was
            # acquiring the slot. Publish before relinquishing ownership.
            with self.cache_lock:
                value = self.recent.get(key)
                if value and 0 <= time.monotonic() - value[0] < 75:
                    return deepcopy(value[1]), {"ms": 0, "tokens": {}, "reused": True}
            return store(self._ask(task, model, epoch))

        result = advice5.share(key, compute)
        if result[1].get("reused"):
            return store(result)
        return result

    def _ask(self, task, model, epoch):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Busy")
        try:
            if advice5.scope.get() and advice5.throttled():
                raise RuntimeError("Provider cooldown")
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if self.process is not None and (
                self.process.model != model or self.epoch != epoch
            ):
                self.process = None
                self.stack.close()
            if self.process is None:
                self.process = self.stack.enter_context(
                    luna_rpc.app(timeout=9, model=model)
                )
                self.epoch = epoch
            answer, metrics = self.process.classify(task, timeout=18)
            if (
                metrics.get("model", model) != model
                or metrics.get("effort", "low") != "low"
            ):
                raise ValueError("Advisor changed")
            answer = advice5.validated(answer)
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
    source = {k: v for k, v in data.items() if k != "adopt"}
    automatic = {k: v for k, v in source.items() if k != "luna"}
    automatic["auto_luna"] = True
    if (
        time.monotonic() - born > 90
        or root != history.digest(str(cwd))
        or before != context
        or models != routeplan.fingerprint(catalog)
        or plan["mode"] != mode
        or sig not in (routeplan.fingerprint(source), routeplan.fingerprint(automatic))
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
        if "candidate4" in earlier:
            plan["candidate4"] = deepcopy(earlier["candidate4"])
        for key in ("usage", "duration_ms", "reused", "advisor"):
            if key in earlier["insight"]:
                info[key] = earlier["insight"][key]
        info.update(
            source="manual",
            suggestion=choice,
            status="Lead updated. Edit consent is separate.",
            reason="Your explicit selection after a second opinion.",
        )
        return
    if plan.get("implicit_target"):
        review = plan.get("prior_review") or {}
        count = review.get("items", 0)
        hint = "Name the target to get a more reliable estimate of the work."
        if count > 1:
            hint = f"The last reply lists {count} priority items. Specify one issue or all of them."
            if review["high"] and not plan["read_only"]:
                hint += " At least one is high priority."
                # Show what the existing high-risk policy would pick for a full
                # repair. Prior assistant content cannot switch the lead.
                if (
                    plan["mode"] == "auto"
                    and not plan["budget_low"]
                    and not plan.get("blocked")
                    and not plan.get("limited")
                    and plan["choice_reason"] == "prior"
                ):
                    family, effort = routing.choose_family(
                        dict(plan, risk="high"), plan["mode"], 0
                    )
                    if any(
                        routing.family_of(k) == family and effort in spec["efforts"]
                        for k, spec in routing.candidates(catalog).items()
                    ):
                        hint += f" For the full high-risk repair, consider {family.title()} {effort.title()}."
        info.update(
            flags=["context"],
            hint=hint,
            reason="Provisional choice. The target of this follow-up is unclear.",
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
        automatic = data.get("auto_luna") is True and "uncertain" in audit["flags"]
        advisor = luna_rpc.current(automatic)
        info["can_ask"] = True
        if not automatic and data.get("luna") is not True:
            return
        info["can_ask"] = False
        token = advice5.scope.set(routeplan.fingerprint((data, catalog)))
        try:
            obs, metrics = worker.ask(text, advisor) if automatic else worker.ask(text)
        finally:
            advice5.scope.reset(token)
        if metrics.get("model", advisor) != advisor:
            raise ValueError("Advisor changed")
        plan["candidate4"] = decision4.propose(plan, audit, fast, obs, catalog)
        if automatic and advisor == luna_rpc.TERRA:
            trial = deepcopy(plan)
            semantic6.fuse(trial, obs, catalog, intent=True, lead=True)
            plan["candidate4"].update(
                assignment=strategy3.labels(trial),
                model=trial["model"],
                effort=trial["effort"],
            )
        obs = dict(obs)
        work = {k: obs.pop(k) for k in ("work", "expertise")}
        available = [routing.family_of(k) for k in routing.candidates(catalog)]
        proposed = strategy3.choose(plan, audit, fast, obs, available)
        model, effort = strategy3.lead(plan, proposed, catalog)
        suggestion = dict(proposed, model=model, effort=effort, **work)
        can_apply = (model, effort) != (plan["model"], plan["effort"])
        info.update(
            source="terra_low" if advisor == luna_rpc.TERRA else "luna_low",
            advisor=advisor,
            suggestion=suggestion,
            can_apply=can_apply,
            status="Advice only. Permissions and assignments stay fixed.",
            usage=metrics["tokens"],
            reused=metrics.get("reused") is True,
            duration_ms=metrics["ms"],
        )
        if (
            automatic
            and advisor == luna_rpc.TERRA
            and semantic6.fuse(
                plan,
                dict(obs, **work),
                catalog,
                intent=semantic6.AUTO_INTENT,
                lead=semantic6.AUTO_LEAD,
            )
        ):
            info = plan["insight"]
            info.update(
                packages=packages(plan["orchestration"]),
                confidence=plan["confidence"],
                can_apply=False,
                status="Automatic task-only interpretation. Original permissions and team retained.",
                reason=f"{plan['category']}, {plan['risk']} risk, Terra task assessment",
            )
        elif proposed["execute"] != strategy3.labels(plan)["execute"]:
            info["hint"] = (
                "The second opinion interpreted the requested action differently. Your task and permission settings take precedence."
            )
        elif automatic:
            # The sealed activation gate did not approve semantic lead switching.
            # Only validated, bounded work labels may refine the lead's checklist.
            graph = orchestra.build(plan, catalog, advice=suggestion)
            if [(p["owner"], p["id"]) for p in graph["packages"] if p["write"]] != [
                (p["owner"], p["id"])
                for p in plan["orchestration"]["packages"]
                if p["write"]
            ]:
                raise ValueError("Changed write ownership")
            plan["orchestration"] = graph
            info.update(
                packages=packages(graph),
                status="Automatic second opinion. The local policy selects the lead and controls access.",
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
