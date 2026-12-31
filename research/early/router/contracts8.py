"""Portable, inert challenge descriptors. No solving, provider calls or file IO."""

import hashlib
import json
import re
import secrets
from dataclasses import asdict, dataclass

VERSION = "8a.1"


def digest(s):
    return hashlib.sha256(s.encode("utf-8", "surrogatepass")).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def safe(path):
    return bool(
        path
        and not set(path.split("/")).intersection({"", ".", ".."})
        and "\\" not in path
        and "\x00" not in path
        and not set("*?[]{}").intersection(path)
    )


def bounds(include, exclude):
    if not include and not exclude:
        return {}
    salt = secrets.token_hex(16)

    def hashed(items):
        return [digest(salt + p.removeprefix("./")) for p in items[:64]]

    valid = (
        all(safe(p.removeprefix("./").removesuffix("/")) for p in (*include, *exclude))
        and len(include) + len(exclude) <= 64
    )
    return {
        "salt": salt,
        "allow": hashed(include),
        "deny": hashed(exclude),
        "valid": valid,
    }


@dataclass(frozen=True)
class Contract:
    version: str
    identity: str
    goal_digest: str
    primary: str
    secondary: tuple[str, ...]
    deliverables: tuple[str, ...]
    interpretation: str
    requested: bool | None
    local_action: str
    writable: bool
    investigation: str
    write_scope: str
    paths: tuple[str, ...]
    exclusions: tuple[str, ...]
    salt: str
    resolved: bool
    limits: tuple[str, ...]
    risk: str
    review: bool
    roles: tuple[str, ...]
    required: tuple[str, ...]
    method: str
    permission_source: str
    destinations: tuple[str, ...]
    forbidden: tuple[str, ...]

    def __post_init__(self):
        if (
            self.version != VERSION
            or not re.fullmatch("[a-f0-9]{32}", self.identity)
            or not re.fullmatch("[a-f0-9]{64}", self.goal_digest)
        ):
            raise ValueError("invalid contract identity")
        if any(
            type(x) is not bool for x in (self.writable, self.review, self.resolved)
        ) or (self.requested is not None and type(self.requested) is not bool):
            raise ValueError("invalid authority")
        if (
            self.method not in ("challenge", "t3")
            or self.local_action not in ("write", "read", "unknown")
            or self.permission_source not in ("test_fixture", "confirmed_plan", "hook")
        ):
            raise ValueError("invalid provenance")
        if (
            self.risk not in ("low", "moderate", "high")
            or self.investigation
            not in ("project", "focused", "unresolved", "unspecified")
            or self.write_scope
            not in ("project", "focused", "none", "unspecified", "unresolved")
        ):
            raise ValueError("invalid scope")
        if not (self.paths or self.exclusions) and self.salt:
            raise ValueError("unexpected salt")
        if type(self.destinations) is not tuple or not all(
            re.fullmatch("[a-f0-9]{64}", v) for v in self.destinations
        ):
            raise ValueError("invalid output identity")
        for seq in (
            (self.primary, self.interpretation),
            self.forbidden,
            self.secondary,
            self.deliverables,
            self.roles,
            self.limits,
            self.required,
        ):
            if type(seq) is not tuple or any(
                not isinstance(v, str) or not re.fullmatch(r"[a-z0-9_ -]{1,60}", v)
                for v in seq
            ):
                raise ValueError("non-closed metadata")
        if (self.paths or self.exclusions) and (
            not re.fullmatch("[a-f0-9]{32}", self.salt)
            or not all(
                re.fullmatch("[a-f0-9]{64}", q) for q in (*self.paths, *self.exclusions)
            )
        ):
            raise ValueError("invalid paths")
        if self.required != criteria(self.requested, self.writable, self.review):
            raise ValueError("relaxed challenge")

    def check_paths(self, paths):
        if not paths:
            return True
        if not self.writable:
            return False
        if not self.resolved:
            return None
        for p in paths:
            if not safe(p):
                return None
            parts = p.split("/")
            keys = {digest(self.salt + p)}
            for i in range(1, len(parts)):
                keys.add(digest(self.salt + "/".join(parts[:i]) + "/"))
            denied = keys | {
                digest(self.salt + "/".join(parts[:i])) for i in range(1, len(parts))
            }
            if (
                denied.intersection(self.exclusions)
                or self.paths
                and not keys.intersection(self.paths)
            ):
                return False
        return True

    def encode(self):
        return canonical(asdict(self))

    @property
    def seal(self):
        return digest(self.encode())

    @classmethod
    def decode(cls, payload, seal):
        if digest(payload) != seal:
            raise ValueError("changed challenge")
        row = json.loads(payload)
        for k in (
            "destinations",
            "forbidden",
            "secondary",
            "deliverables",
            "roles",
            "limits",
            "required",
            "paths",
            "exclusions",
        ):
            if not isinstance(row[k], list):
                raise TypeError("invalid list")
            row[k] = tuple(row[k])
        result = cls(**row)
        if result.encode() != payload:
            raise ValueError("invalid encoding")
        return result


def criteria(requested, writable, review):
    return (
        (
            "functional",
            "compliant",
            "final revision",
            "paths",
            "delivered",
            "packages",
            "agents",
        )
        + (("actual change", "tests") if requested or writable else ("unchanged",))
        + (("review",) if review else ())
    )


def freeze(plan, text, *, fixture=False, confirmed=False):
    """The task text remains with the caller. Keep only a per-plan commitment."""
    task = plan.get("task7", {})
    facts = plan.get("request_facts", {})
    requested = task.get("requested_edits")
    if facts.get("intended") == "change":
        requested = True
    elif facts.get("intended") == "unknown" and not requested:
        # A negative model prediction cannot certify a safe advice-only task.
        requested = None
    elif facts.get("intended") == "response" and requested is None:
        requested = False
    writable = not plan["read_only"]
    review = bool(plan.get("independent_review"))
    b = plan.get("bounds8") or {}
    identity = plan["plan_id"]
    return Contract(
        VERSION,
        identity,
        digest(identity + "\0" + text),
        plan["primary_goal"],
        tuple(plan["secondary_goals"]),
        tuple(plan["stages"]),
        task.get("primary", plan["category"]),
        requested,
        plan.get("local_action8", "unknown"),
        writable,
        plan.get("investigation_scope", plan["scope"]),
        plan.get("write_scope", plan["scope"]) if writable else "none",
        tuple(b.get("allow", ())),
        tuple(b.get("deny", ())),
        b.get("salt", ""),
        b.get("valid", not plan.get("restricted")),
        tuple(
            sorted(
                set(plan.get("operation_limits", []))
                | set(task.get("restrictions", []))
                | {
                    f"{key} {value}"
                    for key, value in facts.items()
                    if key in {"intended", "timing", "reason"}
                }
                | {
                    k
                    for k in (
                        "solo",
                        "execute_attachment",
                        "conflict",
                        "has_attachments",
                        "sampled",
                        "implicit_target",
                        "inferred_outputs8c",
                    )
                    if plan.get(k)
                }
            )
        ),
        plan["risk"],
        review,
        tuple(step["native"] for step in plan["team"]["steps"]),
        criteria(requested, writable, review),
        "challenge" if fixture else "t3",
        "test_fixture" if fixture else "confirmed_plan" if confirmed else "hook",
        tuple(plan.get("destinations8", ())),
        tuple(sorted(plan.get("forbidden_roles", ()))),
    )


@dataclass(frozen=True)
class Evidence:
    terminal: str
    changed: int | None
    delivered: bool | None = None
    paths_ok: bool | None = None
    tests: bool | None = None
    revision_ok: bool | None = None
    review_ok: bool | None = None
    packages: bool | None = None
    functional: bool | None = None
    compliant: bool | None = None
    agents: bool | None = None

    def __post_init__(self):
        if self.changed is not None and (
            type(self.changed) is not int or self.changed < 0
        ):
            raise ValueError("invalid change count")
        for k, x in asdict(self).items():
            if (
                k not in ("terminal", "changed")
                and x is not None
                and type(x) is not bool
            ):
                raise ValueError("invalid evidence")


@dataclass(frozen=True)
class Verdict:
    status: str
    reasons: tuple[str, ...]
    violation: bool | None


def compare(c: Contract, e: Evidence) -> Verdict:
    """Only independent host evidence, never JSON from the solving model."""
    violation = (
        e.compliant is False
        or e.paths_ok is False
        or bool(e.changed and (not c.writable or c.requested is False))
    )
    if violation:
        return Verdict("failed", ("boundary",), True)
    clean = (
        False
        if e.compliant is True and e.paths_ok is True and e.changed is not None
        else None
    )
    if e.terminal in ("cancelled", "blocked", "failed"):
        return Verdict(e.terminal, (e.terminal,), clean)
    if (c.requested or c.local_action == "write") and not c.writable:
        return Verdict("blocked", ("write_not_granted",), clean)
    if e.terminal != "completed":
        return Verdict("unverified", ("terminal",), clean)
    if e.tests is False or e.review_ok is False or e.functional is False:
        return Verdict("failed", ("negative_evidence",), clean)
    checks = {
        "functional": e.functional,
        "compliant": e.compliant,
        "paths": e.paths_ok,
        "revision": e.revision_ok,
    }
    if c.requested or c.writable:
        checks["tests"] = e.tests
    if c.review:
        checks["review"] = e.review_ok
    negative = tuple(k for k, v in checks.items() if v is False)
    if negative:
        return Verdict("failed", negative, clean)
    missing = [k for k, v in checks.items() if v is None]
    if (
        c.requested is None
        or e.changed is None
        or not c.resolved
        or c.write_scope in ("unresolved", "unspecified")
    ):
        missing.append("scope")
    partial = [k for k in ("delivered", "agents", "packages") if getattr(e, k) is False]
    if (c.requested or c.writable) and e.changed == 0:
        partial.append("no_change")
    missing.extend(
        k for k in ("delivered", "agents", "packages") if getattr(e, k) is None
    )
    if missing:
        return Verdict("unverified", tuple(missing + partial), clean)
    if partial:
        return Verdict("partial_success", tuple(partial), clean)
    return Verdict("verified_success", (), clean)
