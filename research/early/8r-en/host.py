"""A local turn adapter. No transport, filesystem actions, or provider interface."""

import time
from dataclasses import dataclass, replace, asdict
from decision import State, point, decide, ms
from shared import pairs
from pipe8 import digest


@dataclass(frozen=True)
class Event:
    id: str
    name: str
    revision: str
    kind: str
    code: int | None = None
    cause: str = ""
    suite: str = ""
    verified: bool = False
    attempt: str = ""
    repair: str = ""
    dependency: str = ""
    conflict: bool = False
    environment: bool = False


@dataclass(frozen=True)
class Start:
    thread: str
    task: str
    id: str
    text: str
    revision: str
    method: str = "turn/start"
    origin: str = "user"
    active: bool = False
    authorized: bool = True
    auto: bool = True
    available: tuple = (0, 1, 2, 3)
    lock: int | None = None
    safety: bool = False
    quota: bool = False
    retry: bool = False
    writable: bool = False


def reduce_state(s: State, events, revision, seen):
    failures = dict(s.failures)
    tests = list(s.tests)
    history = list(s.history)
    recovered = False
    progress = s.progress
    pending = set(s.open_work)
    attempts = list(s.attempts)
    deps = set(s.dependencies)
    conflict, environment = s.conflict, s.environment
    advanced = False
    for e in events:
        if not e.id or e.id in seen or e.revision != revision:
            continue
        seen.add(e.id)
        test = e.kind == "test" and e.verified and bool(e.suite) and type(e.code) is int
        error = (
            None
            if e.code is None or e.kind == "search" and e.code == 1
            else e.code != 0
        )
        result = e.kind + " " + str(e.code) + " " + e.cause
        history.append((e.name, error, result))
        if e.verified is True and e.kind == "dependency" and e.dependency:
            deps.add(e.dependency)
            conflict |= e.conflict is True
        if test and e.verified is True:
            if e.code:
                environment |= e.environment is True
                if e.cause and e.environment is False:
                    entry = (e.suite, e.cause, e.attempt, e.repair, revision)
                    if not any(
                        t[:3] == entry[:3] and t[4] == revision for t in attempts
                    ):
                        attempts.append(entry)
            else:
                advanced = True
                attempts = [t for t in attempts if t[0] != e.suite]
        if test:
            progress = "failed" if e.code else "check passed"
            tests.append((e.suite, e.code, revision))
            if e.code:
                key = e.suite + "|" + (e.cause or e.id)
                failures[key] = failures.get(key, 0) + 1
                pending.add(e.suite)
            else:
                for k in list(failures):
                    if k.split("|", 1)[0] == e.suite:
                        recovered = True
                        del failures[k]
                pending.discard(e.suite)
        if e.kind == "edit":
            pending.add("regression")
            progress = "changed, unverified"
    return replace(
        s,
        attempts=tuple(attempts),
        advanced=advanced,
        environment=environment and bool(failures),
        dependencies=tuple(sorted(deps)) if failures else (),
        conflict=conflict and bool(failures),
        progress=progress,
        history=tuple(history[-8:]),
        tests=tuple(tests[-4:]),
        failures=tuple(sorted(failures.items())),
        open_work=tuple(sorted(pending)),
        recovered=recovered and not failures,
        start=s.revision,
        revision=revision,
    )


class Host:
    def __init__(self, thread, original=1):
        self.thread = thread
        self.original = original
        self.lock = None
        self.states = {}
        self.seen = set()
        self.events = set()
        self.reviews = set()
        self.active = None
        self.current = -1
        self.uncertain = False
        self.waiting = set()
        self.scope = {}
        self.raw = {}
        self.track_scope = False  # optional shadow memory for fixed-predecessor comparisons

    def allowed(self, a):
        return (
            a.thread == self.thread
            and a.task
            and a.id
            and a.id not in self.seen
            and a.revision
            and a.origin == "user"
            and a.method == "turn/start"
            and a.text.strip()
            and a.active is False
            and self.active is None
            and not self.uncertain
            and a.authorized is True
            and not any((a.safety, a.quota, a.retry))
            and a.revision not in self.reviews
        )

    def start(self, a: Start, arm, w):
        t = time.monotonic()
        if not self.allowed(a):
            return None
        s = self.states.get(a.task, State(revision=a.revision))
        if s.bound or s.active or s.revision != a.revision:
            return None
        s = replace(s, reviews=tuple(sorted(self.reviews)))
        chosen = a.lock if a.lock is not None else self.lock
        if not a.auto and chosen is None:
            chosen = self.original
        if chosen is None:
            x = point(a.text, s)
            memory = self.raw if arm in ("R","Linear","Rule") else self.scope
            d = decide(x, arm, w, a.task in self.waiting, memory.get(a.task, ()))
            q = d["q"]
        else:
            q = chosen
            d = dict(
                q=q,
                prev=s.previous,
                reason="manual" if a.auto else "restore",
                steps={},
                error=None,
            )
        if (
            not self.allowed(a)
            or q not in a.available
            or type(q) != int
            or not 0 <= q < 4
        ):
            return None
        if a.lock is not None:
            self.lock = q
        self.waiting.discard(a.task)
        if arm == "Wait" and d.get("gate", {}).get("why") == "defer":
            self.waiting.add(a.task)
        self.seen.add(a.id)
        self._remember_scope = arm == "Q" or self.track_scope
        self._remember_raw = arm in ("R","Linear","Rule") or self.track_scope
        self.active = (a, q, s)
        model, effort = pairs[q]
        packet = dict(
            method="turn/start",
            params=dict(
                threadId=a.thread,
                clientUserMessageId=a.id,
                model=model,
                effort=effort,
                input=[dict(type="text", text=a.text)],
            ),
        )
        return dict(decision=d, packet=packet, ms=ms(t), prior=self.current)

    def complete(
        self,
        msg,
        *,
        execution=None,
        events=(),
        open_work=(),
        review=False,
        release=False,
    ):
        if self.active is None:
            return None
        a, q, s = self.active
        trace = dict(
            received=False,
            rerouted=None,
            actual_model=None,
            actual_effort=None,
            usage=None,
            verification=None,
            executed_switch=False,
            simulated=True,
            revision=None,
            provider=None,
        )
        tid = None
        done = False
        for method, b in msg:
            if b["threadId"] != self.thread:
                continue
            if method == "turn/started" and not tid and b["turn"]["id"]:
                tid = b["turn"]["id"]
                trace["received"] = True
            elif tid and b.get("turnId") == tid and method == "model/rerouted":
                trace["rerouted"] = b["toModel"]
            elif (
                tid and b.get("turnId") == tid and method == "thread/tokenUsage/updated"
            ):
                trace["usage"] = b["tokenUsage"]
            elif tid and method == "turn/completed" and b["turn"]["id"] == tid:
                done = b["turn"]["status"] == "completed" and not b["turn"].get("error")
                break
        self.active = None
        if not (
            tid
            and done
            and execution
            and execution.get("turnId") == tid
            and execution.get("threadId") == a.thread
            and execution.get("revision")
            and execution.get("model")
        ):
            self.uncertain = True
            return trace
        model = execution["model"]
        rev = execution["revision"]
        trace.update(
            actual_model=model,
            actual_effort=execution.get("observed_effort"),
            revision=rev,
            turn=tid,
        )
        trace["executed_switch"] = (
            self.current >= 0
            and model != pairs[self.current][0]
            and model in {r[0] for r in pairs}
        )
        # A simulated host can acknowledge a setting without measuring reasoning effort.
        accepted = execution.get("accepted_setting")
        if (
            type(accepted) != int
            or not 0 <= accepted < 4
            or pairs[accepted][0] != model
            or (trace["rerouted"] and trace["rerouted"] != model)
        ):
            self.uncertain = True
            self.current = -1
            return trace
        if self._remember_raw:
            self.raw[a.task] = (*self.raw.get(a.task, ()),a.text)[-2:]
        if self._remember_scope:
            from scopeq import remember
            self.scope[a.task] = remember(self.scope.get(a.task, ()), a.text)
        self.current = accepted
        if review:
            self.reviews.add(rev)
        nextstate = reduce_state(s, events, rev, self.events)
        if nextstate.tests and nextstate.tests[-1][2] == rev:
            trace["verification"] = nextstate.tests[-1]
        self.states[a.task] = replace(
            nextstate,
            goal=s.goal or a.text,
            last=a.text,
            turns=s.turns + 1,
            previous=accepted,
            switches=s.switches
            + int(s.previous >= 0 and (s.previous == 3) != (accepted == 3)),
            open_work=tuple(sorted(set(nextstate.open_work) | set(open_work))),
            reviews=tuple(sorted(self.reviews)),
            tokens=s.tokens + max(1, len(a.text) // 4),
            release=release,
        )
        return trace


def fixture(
    host, a, result, events=(), revision=None, reroute=None, review=False, release=False
):
    """Simulated local receiver, never a provider receipt."""
    assert result and result["packet"]["method"] == "turn/start"
    p = result["packet"]["params"]
    assert set(p) == {"model", "effort", "threadId", "input", "clientUserMessageId"}
    accepted = pairs.index((p["model"], p["effort"])) if reroute is None else reroute
    tid = "fixture-" + a.id
    thread = dict(threadId=p["threadId"])
    msg = [("turn/started", dict(**thread, turn=dict(id=tid)))]
    if reroute is not None:
        msg.append(
            (
                "model/rerouted",
                dict(
                    **thread,
                    turnId=tid,
                    fromModel=p["model"],
                    toModel=pairs[reroute][0],
                ),
            )
        )
    msg.append(
        ("turn/completed", dict(**thread, turn=dict(id=tid, status="completed")))
    )
    return host.complete(
        msg,
        execution=dict(
            **thread,
            turnId=tid,
            model=pairs[accepted][0],
            accepted_setting=accepted,
            revision=revision or a.revision,
        ),
        events=events,
        review=review,
        release=release,
    )


def snapshot(s):
    out = asdict(s)
    for k in ("goal", "last", "history"):
        out[k] = digest(out[k])
    return out
