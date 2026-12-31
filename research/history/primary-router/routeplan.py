"""The RoutePlan boundary. Drafts are process-local. Only committed summaries cross into SQLite."""

import hashlib
import json
import re
import secrets
import subprocess
import threading
import time
from collections import OrderedDict
from functools import wraps
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

import continuation
import history

VERSION = 2
MARK = re.compile(r"(?:^|\n)\[T3 Route v2 ([0-9a-f]{32})\]\s*\Z")
ANY_MARK = re.compile(r"\[T3 Route v2 [0-9a-f]{32}\]")
DRAFTS = OrderedDict()
LOCK = threading.RLock()


def serialized(func):
    @wraps(func)
    def call(*args, **kwargs):
        with LOCK:
            return func(*args, **kwargs)

    return call


@serialized
def take(plan_id):
    return DRAFTS.pop(plan_id, None)


def checkout(cwd):
    """Revalidate project directory identity, Git branch and HEAD before use."""
    root = Path(cwd).resolve(strict=True)
    identity = root.stat()
    revision = b""
    if any((p / ".git").exists() for p in (root, *root.parents)):
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                str(root),
                "rev-parse",
                "--git-dir",
                "--abbrev-ref",
                "HEAD",
            ],
            capture_output=True,
            timeout=2,
            check=False,
        )
        revision = result.stdout
        if result.returncode == 0:
            revision += subprocess.check_output(
                ["git", "--no-optional-locks", "-C", str(root), "rev-parse", "HEAD"],
                timeout=2,
            )
    return fingerprint([identity.st_dev, identity.st_ino, str(root), revision.hex()])


def workspace(cwd):
    root = Path(cwd).resolve(strict=True)
    # A linked worktree has a different cwd but shares Git's common directory.
    if any((p / ".git").exists() for p in (root, *root.parents)):
        check = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                str(root),
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ],
            capture_output=True,
            timeout=2,
            check=False,
        )
        if check.returncode == 0:
            return history.digest(
                str(Path(check.stdout.decode().strip()).resolve(strict=True))
            )
    return history.digest(str(root))


def claim(db, plan_id, session):
    if (
        not session
        or not db.execute(
            "UPDATE route_commits SET claimed=1, session=? WHERE id=? AND claimed=0 AND expires>? AND (session IS NULL OR session=?)",
            (history.digest(session), plan_id, time.time(), history.digest(session)),
        ).rowcount
    ):
        raise ValueError("Already used route")


class RequestFacts(TypedDict):
    intended: Literal["change", "response", "unknown"]
    timing: Literal["now", "deferred", "unknown"]
    reason: str


class RoutePlan(TypedDict):
    checkout8e: NotRequired[str]
    session8c: NotRequired[str | None]
    decision8c: NotRequired[dict]
    request_facts: NotRequired[RequestFacts]
    local_action8: NotRequired[str]
    mode: NotRequired[str]
    visual: NotRequired[bool]
    tools: NotRequired[list[str]]
    independent_review: NotRequired[bool]
    choice_reason: NotRequired[str]
    solo: NotRequired[bool]
    agents_requested: NotRequired[bool]
    project_wide: NotRequired[bool]
    feedback_only: NotRequired[bool]
    affinity7: NotRequired[str | None]
    forecast7: NotRequired[list]
    decision_ms: NotRequired[float]
    version: Literal[2]
    plan_id: str
    insight: NotRequired[dict]
    orchestration: NotRequired[dict]
    has_attachments: NotRequired[bool]
    primary_goal: str
    secondary_goals: list[str]
    stages: list[str]
    specialists: list[str]
    permission: Literal["read", "write"]
    read_only: bool
    category: str
    action: str
    role: str
    risk: str
    scope: str
    complexity: int
    confidence: float
    model: str
    effort: str
    parallelism: int
    team: dict
    graph: list[dict]
    strategy: str
    verification: list[str]
    parallelizable: bool


def scope_proof(plan):
    """Bind the chosen actions and exact bounds before consent can be collected."""
    return fingerprint(
        [
            plan.get(k)
            for k in (
                "actions8f",
                "interpretation8g",
                "task8i",
                "review_parent8h",
                "permission",
                "read_only",
                "bounds8",
                "restricted",
                "write_scope",
                "operation_limits",
                "excluded_roles8f",
                "request_facts",
                "delegation8f",
            )
        ]
    )


def validate(plan: RoutePlan, *, text=None):
    task = plan.get("task8i")
    if task and (task["actions"] != plan["actions8f"] or task["writing"] == plan["read_only"] or task["next"] != plan["decision8c"]["next"]):
        raise ValueError("Inconsistent action evidence")
    if "scope_proof8f" in plan or "actions8f" in plan:
        import schema8g

        schema8g.validate(plan.get("actions8f"))
        graph = plan.get("orchestration")
        duties = [a["index"] for a in plan["actions8f"] if a["review_after"]]
        if (
            graph
            and duties
            and (
                graph.get("review_actions") != duties or not graph.get("require_review")
            )
        ):
            raise ValueError("Missing review handoff")
        if (
            not plan["read_only"]
            and any(a["review_after"] for a in plan["actions8f"])
            and (
                not plan["independent_review"]
                or "independent review" not in plan["verification"]
            )
        ):
            raise ValueError("Missing mandatory review")
        if plan.get("scope_proof8f") != scope_proof(plan) or not set(
            plan.get("excluded_roles8f", ())
        ).issubset(plan.get("forbidden_roles", ())):
            raise ValueError("Changed scope or action chain")
        # Routing may preserve leading or trailing whitespace.
        if text is not None and (plan.get("delegation8f") or {}).get("task") not in {
            hashlib.sha256(value.encode()).hexdigest() for value in (text, text.strip())
        }:
            raise ValueError("Changed task")
        if not plan["read_only"]:
            b = plan.get("bounds8") or {}
            if (
                plan.get("restricted")
                and not b.get("valid")
                or b.get("allow")
                and plan["write_scope"] != "focused"
                or set(b.get("allow", ())) & set(b.get("deny", ()))
            ):
                raise ValueError("Invalid writing boundary")

    if (
        not RoutePlan.__required_keys__.issubset(plan)
        or plan["version"] != VERSION
        or not re.fullmatch("[0-9a-f]{32}", plan["plan_id"])
        or plan["permission"] != ("read" if plan["read_only"] else "write")
        or not 1 <= plan["complexity"] <= 5
        or not 0 <= plan["confidence"] <= 1
        or not 1 <= plan["parallelism"] <= 4
        or not plan["model"]
        or not plan["effort"]
        or (plan["team"]["solo"] and plan["team"]["steps"])
        or (plan["read_only"] and "implementation" in plan["stages"])
    ):
        raise ValueError("Invalid route plan")
    decision = plan.get("decision8c")
    if decision and (decision["next"] == "execute") == plan["read_only"]:
        raise ValueError("Decision disagrees with plan")
    facts = plan.get("request_facts")
    if facts is not None:
        if (
            facts.get("intended") not in ("change", "response", "unknown")
            or facts.get("timing") not in ("now", "deferred", "unknown")
            or not re.fullmatch("[a-z-]{1,60}", facts.get("reason", ""))
        ):
            raise ValueError("Invalid request facts")
        if not plan["read_only"] and (
            facts["intended"] != "change"
            or facts["timing"] != "now"
            or facts["reason"] != "positive-directive"
            or plan.get("local_action8") != "write"
        ):
            raise ValueError("Missing current directive")
    done = set()
    for node in plan["graph"]:
        if (
            node["id"] in done
            or not done.issuperset(node["requires"])
            or (node["write"] and (node["owner"] != "lead" or plan["read_only"]))
        ):
            raise ValueError("Inconsistent route dependencies")
        done.add(node["id"])
    return plan


def assemble(plan, team, *, catalog=None, context=None) -> RoutePlan:
    # Automatic helpers have no write ownership. The lead integrates once.
    nodes = []
    active = []
    for step in team["steps"]:
        if step["phase"] == "start":
            active.append(step["native"])
            nodes.append(
                {
                    "id": step["native"],
                    "owner": step["native"],
                    "requires": [],
                    "write": False,
                }
            )
    previous = []
    for stage in plan["stages"]:
        need = previous
        if stage != "research":
            need = previous + active
            active = []
        nodes.append(
            {
                "id": "lead:" + stage,
                "owner": "lead",
                "requires": need,
                "write": stage == "implementation",
            }
        )
        previous = ["lead:" + stage]
    if active:
        nodes.append(
            {
                "id": "lead:synthesis",
                "owner": "lead",
                "requires": previous + active,
                "write": False,
            }
        )
        previous = ["lead:synthesis"]
    for step in team["steps"]:
        if step["phase"] == "after":
            name = step["native"] + ":final"
            nodes.append(
                {
                    "id": name,
                    "owner": step["native"],
                    "requires": previous,
                    "write": False,
                }
            )
            previous = [name]
    verification = ["evidence"] if plan["read_only"] else ["diff", "targeted tests"]
    if plan["restricted"]:
        verification.append("path scope")
    if plan["migrating"] and not plan["read_only"]:
        verification.extend(["integrity", "rollback"])
    if plan["independent_review"] and not plan["read_only"]:
        verification.append("independent review")
    parallel = bool(team["optional_parallel"])
    plan.update(
        version=VERSION,
        plan_id=secrets.token_hex(16),
        team=team,
        graph=nodes,
        strategy="parallel investigation"
        if parallel
        else "sequential review"
        if team["steps"]
        else "single lead",
        verification=verification,
        parallelizable=parallel,
    )
    if plan.get("actions8f"):
        if plan["read_only"]:
            plan["write_scope"] = "none"
            if plan.get("task8i"):
                plan["task8i"].update(writing=False, next=plan["decision8c"]["next"], actions=plan["actions8f"])
                plan["interpretation8g"]["next"] = plan["decision8c"]["next"]
            for step in plan["actions8f"]:
                step.update(permitted=False, consent_required=False)
        plan["excluded_roles8f"] = list(plan.get("forbidden_roles", ()))
        plan["scope_proof8f"] = scope_proof(plan)
    if catalog is not None:
        import journey
        import orchestra

        plan["orchestration"] = orchestra.build(plan, catalog)
        journey.followup(plan, context)
    return validate(plan)


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@serialized
def remember(data, plan, cwd, catalog, directive, context):
    # No prompt, file list, attachment bytes, free-form context or user-supplied path survives.
    # T3 hashes the canonical JSON attachment array before preview. Keep only a bit.
    plan["has_attachments"] = bool(data.get("image")) or data.get(
        "attachments"
    ) not in (None, "", "[]", hashlib.sha256(b"[]").hexdigest())
    if not plan["read_only"]:
        plan["checkout8e"] = checkout(cwd)
    now = time.monotonic()
    while DRAFTS and (len(DRAFTS) >= 128 or now - next(iter(DRAFTS.values()))[0] > 90):
        DRAFTS.popitem(last=False)
    DRAFTS[plan["plan_id"]] = (
        now,
        fingerprint([data, plan]),
        plan,
        history.digest(str(cwd)),
        fingerprint(catalog),
        directive,
        context,
    )


def _latest_turn(data, session, turn):
    """Match the newest projected root without reading assistant messages."""
    import sqlite3

    import telemetry

    try:
        with telemetry.projections() as t3:
            rows = t3.execute(
                """SELECT json_extract(p.payload_json,'$.nativeTurnRef.nativeId')
                   FROM orchestration_v2_projection_threads t
                   JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id
                   JOIN orchestration_v2_projection_run_attempts a ON a.run_id=r.run_id
                   JOIN orchestration_v2_projection_provider_turns p
                     ON p.thread_id=t.thread_id AND p.run_attempt_id=a.attempt_id AND p.node_id=a.root_node_id
                   JOIN orchestration_v2_projection_provider_threads pt
                     ON pt.provider_thread_id=p.provider_thread_id AND pt.thread_id=t.thread_id
                   WHERE t.thread_id=? AND t.project_id=? AND t.deleted_at IS NULL
                     AND r.ordinal=(SELECT MAX(ordinal) FROM orchestration_v2_projection_runs WHERE thread_id=t.thread_id)
                     AND a.attempt_ordinal=(SELECT MAX(attempt_ordinal) FROM orchestration_v2_projection_run_attempts WHERE run_id=r.run_id)
                     AND pt.provider_instance_id='codex' AND r.status='completed' AND p.status='completed'
                     AND json_extract(pt.payload_json,'$.nativeThreadRef.nativeId')=?
                   LIMIT 2""",
                (data["thread"], data.get("project"), session),
            ).fetchall()
    except (OSError, sqlite3.Error):
        return False
    return (
        len(rows) == 1
        and isinstance(rows[0][0], str)
        and bool(turn)
        and history.digest(rows[0][0]) == turn
    )


def _progress(row):
    """Content-free observations only, never previous permission or advice."""
    import understanding

    result = {"version": 1}
    choices = {
        "goal": (
            *understanding.LABELS,
            "rebuild",
            "question",
            "explain",
            "confirm",
            "prompt",
            "feedback",
            "plan",
        ),
        "phase": history.PHASES,
        "issue": history.ISSUES,
        "checks": history.EVIDENCE,
        "review": (*history.EVIDENCE, "missing"),
        "state": (
            "checked",
            "unchanged",
            "unverified",
            "contracts",
            "unexpected_edits",
            "changed",
        ),
    }
    for key, values in choices.items():
        if row[key] in values:
            result[key] = row[key]
    if row["final_answer"] in (0, 1):
        result["delivered"] = bool(row["final_answer"])
    if type(row["reassessments"]) is int and 0 <= row["reassessments"] <= 3:
        result["replans"] = row["reassessments"]
    for key in ("needs_review", "solo"):
        if row[key] in (0, 1):
            result[key] = bool(row[key])
    if row["package_counts"] is not None:
        try:
            packages = json.loads(row["package_counts"])
            total, receipts = packages["total"], packages["receipts"]
            if (
                type(total) is int
                and type(receipts) is int
                and 0 <= receipts <= total <= 128
            ):
                result["receipts"] = receipts
                result["unconfirmed"] = total - receipts
        except (ValueError, TypeError, KeyError, RecursionError):
            pass
    if row["corrected"] or row["regression"] or row["routing_error"]:
        result["needs_attention"] = True
    return result


def context_for(db, session, data=None, *, cwd=None):
    if not session:
        return None
    now = time.time()
    row = db.execute(
        """SELECT j.category,j.language,e.scope,j.id,j.turn,j.workspace,j.origin,j.created,j.phase,j.issue,
           e.solo,e.needs_review,a.package_counts,
           j.corrected,j.regression,r.routing_error,r.goal,e.state,e.checks,e.review,a.final_answer,a.reassessments
           FROM jobs j LEFT JOIN turn_evidence e ON j.id=e.job
           LEFT JOIN route_outcomes r ON j.id=r.job LEFT JOIN observation4 a ON j.id=a.job
           WHERE j.session=? AND j.created>? ORDER BY j.created DESC,j.rowid DESC LIMIT 1""",
        (history.digest(session), now - 86400),
    ).fetchone()
    if (
        not row
        or row["origin"] != "prompt"
        or not row["turn"]
        or type(row["created"]) not in (int, float)
        or row["created"] > now
    ):
        return None
    if cwd is not None and row["workspace"] != history.digest(str(Path(cwd).resolve())):
        return None
    if (
        data
        and data.get("thread")
        and data.get("run_revision") != fingerprint([])
        and not _latest_turn(data, session, row["turn"])
    ):
        return None
    import journey
    import routing
    import understanding

    if (
        row["category"] not in understanding.LABELS
        or row["language"] not in (*routing.LANGUAGES, "other")
        or row["scope"] not in ("focused", "project", "unresolved", "unspecified")
        or not re.fullmatch("[a-f0-9]{16}", row["id"] or "")
    ):
        return None
    result = {k: row[k] for k in ("category", "language", "scope", "id")}
    result["progress"] = _progress(row)
    review = continuation.prior_review(data, session, row["turn"])
    if review:
        result["reply_revision"] = review["revision"]
        if review["review"]:
            result["prior_review"] = review["review"]
    code = journey.next_step(result["id"], row["state"] in ("checked", "unchanged"))
    if code:
        result["reassessment"] = code
    return result


def load(db, plan_id, text, session=None, cwd=None, *, delivered=False):
    row = db.execute(
        "SELECT payload,proof,session,workspace,claimed FROM route_commits WHERE id=? AND expires>?",
        (plan_id, time.time()),
    ).fetchone()
    if (
        not row
        or (delivered and not row[4])
        or row[1] != fingerprint([plan_id, text.strip()])
        or (row[2] and row[2] != history.digest(session))
        or (cwd is not None and row[3] != workspace(cwd))
    ):
        raise ValueError("Route expired or changed")
    plan = json.loads(row[0])
    if (
        cwd
        and plan.get("root8c")
        and history.digest(str(Path(cwd).resolve())) != plan["root8c"]
    ):
        raise ValueError("Wrong checkout")
    if cwd and plan.get("checkout8e") and plan["checkout8e"] != checkout(cwd):
        raise ValueError("Checkout changed")
    if delivered and plan.get("root8c") and not plan["read_only"]:
        import capacity

        if not cwd or capacity.read_only_mount(cwd) is not False:
            raise ValueError("Write access changed")
    return validate(plan)


def writer_busy(db, project):
    now = time.time()
    return bool(
        db.execute(
            """SELECT 1 FROM route_commits WHERE workspace=? AND writing=1 AND expires>?
          UNION ALL SELECT 1 FROM route_outcomes r JOIN jobs j ON r.job=j.id
          WHERE r.workspace=? AND j.origin!='advice' AND j.writable=1 AND j.status IN ('starting','running','verifying','recovering','uncertain','stale') LIMIT 1""",
            (project, now, project),
        ).fetchone()
    )


def reserved(db):
    now = time.time()
    # Local reservations close the gap between simultaneous submits and T3 projections.
    pending = db.execute(
        "SELECT coalesce(sum(slots),0) FROM route_commits WHERE expires>?", (now,)
    ).fetchone()[0]
    active = db.execute(
        """SELECT coalesce(sum(j.slots),0) FROM jobs j JOIN route_outcomes r ON j.id=r.job
        WHERE j.origin!='advice' AND j.status IN ('starting','running','verifying','recovering','uncertain')""",
    ).fetchone()[0]
    return pending, active


def commit(data, db, catalog, cwd, host, windows, session, available):
    import capacity

    plan_id = data["plan_id"]
    record = take(plan_id)
    if not record:
        return {"error": "stale"}
    born, signature, plan, root, models, directive, context = record
    # Classification can propose writing, never authorize it. Consent is one-shot and
    # specific to the exact preview. It cannot change a read-only decision.
    try:
        validate(plan, text=data["text"])
    except (ValueError, TypeError, KeyError):
        return {"error": "stale"}
    if plan.get("session8c") != history.digest(session):
        return {"error": "stale"}
    if plan.get("checkout8e") and plan["checkout8e"] != checkout(cwd):
        return {"error": "stale"}
    if not plan["read_only"] and data.get("edit_consent") != plan_id:
        return {"error": "edits_unconfirmed"}
    if (
        (not plan["read_only"] and capacity.read_only_mount(cwd) is not False)
        or time.monotonic() - born > 90
        or signature
        != fingerprint(
            [
                {k: v for k, v in data.items() if k not in ("plan_id", "edit_consent")},
                plan,
            ]
        )
        or root != history.digest(str(cwd))
        or models != fingerprint(catalog)
        or data.get("truncated")
        or any(w["remaining_percent"] <= 0 for w in windows)
    ):
        return {"error": "stale"}
    for step in plan["team"]["steps"]:
        spec = available.get(step["native"], {})
        if any(spec.get(k) != step[k] for k in ("model", "effort")):
            return {"error": "stale"}
    project = workspace(cwd)
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if (
        context_for(db, session, data, cwd=cwd) != context
        or history.setting(db, "mode") != plan["mode"]
    ):
        return {"error": "stale"}
    pending, active = reserved(db)
    if host.get("active_lanes") is None and plan["team"]["steps"]:
        return {"error": "stale"}
    host["active_lanes"] = max(active, host.get("active_lanes") or 0) + pending
    low = any(w["remaining_percent"] <= 10 for w in windows)
    slots = plan["parallelism"]
    if (
        host["active_lanes"] + slots > 4
        or low != plan["budget_low"]
        or capacity.width(host, slots, not plan["read_only"], plan["mode"], low) < slots
    ):
        return {"error": "stale"}
    import adapter8

    plan["root8c"] = history.digest(str(Path(cwd).resolve()))
    adapter8.commit(plan, data["text"], confirmed=True)
    directive = (directive + "\n" if directive else "") + f"[T3 Route v2 {plan_id}]"
    text = data["text"].strip() + "\n\n" + directive
    db.execute("DELETE FROM route_commits WHERE expires<=?", (time.time(),))
    if not plan["read_only"] and writer_busy(db, project):
        return {"error": "stale"}
    db.execute(
        "INSERT INTO route_commits(id,expires,slots,proof,session,payload,workspace,writing) VALUES(?,?,?,?,?,?,?,?)",
        (
            plan_id,
            time.time() + 180,
            slots,
            fingerprint([plan_id, text]),
            history.digest(session),
            json.dumps(plan),
            project,
            int(not plan["read_only"]),
        ),
    )
    import review8h

    review8h.register(db, plan, data["text"], project)
    return {"ok": True, "directive": directive}
