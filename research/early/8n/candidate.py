"""One disabled delta over Cap. No path names, user prose or label inputs."""

from dataclasses import dataclass, asdict
from hashlib import sha256
from evidence import events
from handoff import decide, load, SHADOW
from model import choose, prob


@dataclass(frozen=True)
class Signal:
    origin: str = "unknown"
    status: int | None = None
    files: int | None = None
    hunks: int | None = None
    lines: int | None = None
    fingerprint: str | None = None
    revision: str | None = None
    unresolved: bool | None = None
    recovered: bool | None = None

    def compact(self):
        return (
            self.status == 0
            and self.files == 1
            and self.hunks is not None
            and 0 < self.hunks <= 3
            and self.lines is not None
            and 0 < self.lines <= 32
        )


def shape(text):
    """Read unified hunk ranges and verify both lengths. Never apply the patch."""
    lines = text.splitlines()
    files = hunks = changes = old = new = 0
    payload = []

    def count(s, sign):
        if not s.startswith(sign):
            raise ValueError
        a, _, b = s[1:].partition(",")
        if not a.isdigit():
            raise ValueError
        return int(b or "1")

    try:
        for i, s in enumerate(lines):
            if s.startswith("\\ No newline"):
                continue
            if old or new:
                if not s or s[0] not in " +-":
                    return {}
                old -= s[0] != "+"
                new -= s[0] != "-"
                if min(old, new) < 0:
                    return {}
                changes += s[0] != " "
                payload.append(s)
            elif (
                s.startswith("--- ")
                and i + 1 < len(lines)
                and lines[i + 1].startswith("+++ ")
            ):
                files += 1
                payload.extend(lines[i : i + 2])
            elif s.startswith("@@ "):
                parts = s.split()
                if not files or parts[3] != "@@":
                    return {}
                old, new = count(parts[1], "-"), count(parts[2], "+")
                if min(old, new) < 0:
                    return {}
                hunks += 1
                payload.append(s)
        if old or new or not changes or not files:
            return {}
    except (ValueError, IndexError):
        return {}
    return dict(
        files=files,
        hunks=hunks,
        lines=changes,
        fingerprint=sha256("\n".join(payload).encode()).hexdigest(),
    )


def proxy(messages):
    """Untrusted offline hint. Ignore any embedded 'check' and host-like metadata."""
    linked, pending, stray = events(messages)
    if pending or stray or not linked:
        return Signal()
    codes = []
    diffs = {}
    for m in linked:
        s = (m.get("content") or "").strip()
        head, sep, body = s.partition("</returncode>")
        try:
            code = (
                int(head.removeprefix("<returncode>"))
                if sep and head.startswith("<returncode>")
                else None
            )
        except ValueError:
            code = None
        codes.append(code)
        d = shape(body)
        if d:
            diffs[d["fingerprint"]] = d
    status = next((c for c in codes if c), None if None in codes else 0)
    return Signal(
        "tool-proxy", status, **(next(iter(diffs.values())) if len(diffs) == 1 else {})
    )


def adjust(cap, free, signal):
    if signal.unresolved or signal.status not in (0, None):
        return 3, "fault-veto" if cap == 2 else "fault-hold"
    if free < cap and signal.compact():
        return 2, "compact-change"
    return cap, "cap-insufficient" if not signal.compact() else "cap-agreement"


def advise(j, d, p, s, ctx=SHADOW):
    out = decide(j, d, p, "Cap", ctx)
    if out["excluded"]:
        return out
    fit = load(j)[0]["L"]
    top = prob(d["x"], fit["w"], fit["b"])
    cut = float(fit["cut"])
    margin = float(fit["margin"])
    cap = out["advice"]
    free = max(2, choose(top, p, cut, 0))
    q, reason = adjust(cap, free, s)
    distance = out["top"] - cut + margin
    priority = (
        2 + distance
        if reason.startswith("fault")
        else distance - margin * int(s.compact())
    )
    return dict(
        out,
        advice=q,
        cap=cap,
        free=free,
        why=reason,
        signal=asdict(s),
        fallback=reason == "cap-insufficient",
        priority=priority,
        cut=cut,
        margin=margin,
    )
