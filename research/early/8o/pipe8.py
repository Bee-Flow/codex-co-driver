"""Adapter protocol v1. One private child per active implementation."""

import json, subprocess, os, time, select, hashlib
from dataclasses import dataclass, asdict


def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()


def ms(t):
    return round(1000 * (time.monotonic() - t), 4)


class Workers:
    commands = {
        "V": ["./saar"],
        "W": ["W/bin/python", "-IB", "stage.py"],
        "R": [os.environ["P"], "-IB", "bert.py"],
    }

    def __init__(self):
        self.live = {}
        self.force = False

    def send(self, name, data):
        t = time.monotonic()
        cold = name not in self.live
        if cold:
            self.live[name] = subprocess.Popen(
                self.commands[name],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        p = self.live[name]
        if p.poll() is not None:
            raise RuntimeError("worker unavailable")
        print(json.dumps(data), file=p.stdin, flush=True)
        if not select.select([p.stdout], [], [], 60)[0]:
            raise TimeoutError(name)
        out = json.loads(p.stdout.readline())
        return dict(input=digest(data), output=out, ms=ms(t), cold=cold)

    def close(self):
        for p in self.live.values():
            p.stdin.close()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait()
            p.stdout.close()
        self.live.clear()


@dataclass(frozen=True)
class State:
    goal: str = ""
    last: str = ""
    start: str = ""
    revision: str = ""
    previous: int = -1
    turns: int = 0
    switches: int = 0
    history: tuple = ()
    failures: tuple = ()
    tests: tuple = ()
    progress: str = "unknown"
    recovered: bool = False
    open_work: tuple = ()
    reviews: tuple = ()
    active: bool = False
    bound: bool = False
    warmth: float | None = None
    tokens: int = 0
    release: bool = False
    budget: int | None = None


@dataclass(frozen=True)
class Point:
    text: str
    state: State
    scores: tuple
    cut: float
    margin: float
    signal: dict
    semantic: str
    certainty: float
    shadow: bool = False

    def key(self):
        return digest(asdict(self))


def context(x):
    s = x.state
    return (
        f"Goal: {s.goal[:160]}\nLast level: {s.previous}. Checks: {s.tests[-2:]}. "
        f"Recent tools: {[(e[0], e[1]) for e in s.history[-3:]]}. "
        f"Failures: {s.failures}. Recovered: {s.recovered}. Open: {s.open_work}.\n{x.text}"
    )


def session(x, q, gap):
    s = x.state
    model = lambda r: "Astra" if r == 3 else "Sol"
    return dict(
        Base=model(q),
        Gap=gap,
        Session=dict(
            ID=digest(s.goal)[:16],
            PreviousModel=model(s.previous),
            PreviousListed=True,
            TurnIndex=s.turns,
            MemoryPresent=True,
            MemoryTurnCount=s.turns,
            MemorySwitchCount=s.switches,
            HistoryTokens=s.tokens,
            ContextTokens=s.tokens + max(1, len(x.text) // 4),
            MemoryEstimatedCachedTokens=int(s.tokens * (s.warmth or 0)),
            CacheWarmthOK=s.warmth is not None,
            CacheWarmth=s.warmth or 0,
            ActiveToolLoop=s.active,
            HasNonPortableContext=s.bound,
            Phase="tool_loop" if s.active else "user_turn",
            ReleaseHonored=s.release,
        ),
    )


def stage(x):
    s = x.state
    return dict(
        goal=s.goal or x.text,
        text=x.text if s.history and not x.shadow else "",
        history=s.history[-8:],
    )
