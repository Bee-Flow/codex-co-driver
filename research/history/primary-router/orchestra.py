"""Plan bounded work over an existing RoutePlan. No provider, prompt or filesystem access."""

import re
from copy import deepcopy
from graphlib import TopologicalSorter

import routeplan
import routing
import semjudge
import teams

# Acceptance and observable evidence are deliberately separate. Only closed labels
# cross the plan boundary, never generated briefs, prompt fragments or file names.
SUPPORT = {
    "terminology": (
        "writer",
        "Identify terms, tone, formatting and references that must survive translation.",
        "terminology and formatting constraints",
    ),
    "audience": (
        "writer",
        "Determine audience, source claims and required format before drafting.",
        "source and audience checklist",
    ),
    "distribution": (
        "researcher",
        "Check missing values, units and selection bias before drawing conclusions.",
        "data quality observations",
    ),
    "readiness": (
        "infra",
        "Identify prerequisites, authority boundaries and a safe recovery plan.",
        "readiness assessment",
    ),
    "investigation": (
        "researcher",
        "Trace a representative case to its cause and test an alternative explanation.",
        "reproduction or source trace",
    ),
    "measurement": (
        "performance",
        "Establish a repeatable baseline and freeze workload and resources.",
        "baseline and variance",
    ),
    "design": (
        "architect",
        "Select boundaries, failure behavior and a compatible transition.",
        "design and rejected alternative",
    ),
    "compatibility": (
        "integrator",
        "Freeze public contracts, compatibility constraints and rollback conditions.",
        "contract baseline",
    ),
    "validation": (
        "tester",
        "Identify observable success, failure and regression cases.",
        "test strategy",
    ),
    "scope": (
        "scout",
        "Resolve the target and exclusions from project evidence before proceeding.",
        "confirmed boundaries",
    ),
    "preservation": (
        "migration",
        "Identify data invariants, interruption recovery and safe rollback.",
        "rollback and integrity criteria",
    ),
}
INTENT_WORK = {
    "performance": "measurement",
    "debugging": "investigation",
    "research": "investigation",
    "architecture": "design",
    "planning": "design",
    "integration": "compatibility",
    "migration": "compatibility",
    "testing": "validation",
    "data": "distribution",
    "writing": "audience",
    "translation": "terminology",
    "operations": "readiness",
}
DOMAINS = {
    "frontend": "Verify the requested interaction and accessibility states at phone and desktop sizes.",
    "backend": "Check request, response and failure behavior at service boundaries.",
    "database": "Check storage invariants and recovery on disposable fixtures.",
    "operations": "Check operational prerequisites, reproducibility and recovery boundaries.",
    "quality": "Exercise acceptance and failure cases with the project runner.",
    "analysis": "Link claims to sources and disclose assumptions and uncertainty.",
    "architecture": "Justify the chosen boundaries and compatibility trade-offs.",
}
RECOVERY = {
    "regression": "validation",
    "finding": "investigation",
    "contracts": "compatibility",
    "scope": "scope",
    "stalled": "investigation",
    "changed": "compatibility",
}
STOP = {"quota", "permission", "conflict", "unavailable", "capacity"}
REVISION = re.compile("[0-9a-f]{24}")
REFERENCE = re.compile("[0-9a-f]{24}(?:[0-9a-f]{8})?")


def _suggest(pool, difficulty, expertise):
    """Theoretical best fit for a separately selectable worker. No reassignment."""
    floor = expertise in {
        "reviewer",
        "architect",
        "migration",
        "database",
        "architecture",
    }
    level = max(difficulty, 4 if floor else 1)
    family = ("terra", "terra", "sol", "astra", "astra")[level - 1]
    efforts = ("low", "medium", "medium", "high", "high")
    allowed = (
        ("high", "xhigh", "max")
        if floor
        else ("medium", "high", "xhigh", "max")
        if level >= 3
        else ("low", "medium", "high")
    )
    for candidate in dict.fromkeys((family, "astra", "sol", "terra")):
        if floor and candidate != "astra":
            continue
        for model, spec in pool.items():
            if routing.family_of(model) == candidate:
                for effort in (efforts[level - 1], *allowed):
                    if effort in spec["efforts"]:
                        return {"model": model, "effort": effort}
    return None


def _supports(plan, advice, depth):
    goals = []
    if plan["scope"] in ("unspecified", "unresolved"):
        goals.append("scope")
    if "research" in plan["stages"] or "deep research" in plan["secondary_goals"]:
        goals.append("investigation")
    if plan.get("migrating"):
        goals.append("preservation")
    if plan["team"].get("requires_contract_freeze") or plan.get("shared"):
        goals.append("compatibility")
    if "design" in plan["stages"]:
        goals.append("design")
    if depth >= 3 and not plan.get("routine"):
        for intent in (plan["category"], advice.get("intent")):
            if isinstance(intent, str) and intent in INTENT_WORK:
                goals.append(INTENT_WORK[intent])
        work = advice.get("work")
        if (
            isinstance(work, str)
            and work in semjudge.QUESTIONS["work"]["criteria"]
            and work != "none"
        ):
            goals.append(work)
        if depth >= 4 and not plan["read_only"]:
            goals.append("validation")
    order = (
        "scope",
        "audience",
        "terminology",
        "distribution",
        "readiness",
        "investigation",
        "measurement",
        "preservation",
        "compatibility",
        "design",
        "validation",
    )
    return [goal for goal in order if goal in goals]


def _prioritize(packages):
    by_id = {p["id"]: p for p in packages}
    deps = {key: p["needs"] for key, p in by_id.items()}
    if (
        not packages
        or len(by_id) != len(packages)
        or any(set(row) - by_id.keys() for row in deps.values())
    ):
        raise ValueError("Invalid work package dependency")
    for p in packages:
        p["priority"] = 1
    order = list(TopologicalSorter(deps).static_order())
    for key in reversed(order):
        for parent in deps[key]:
            by_id[parent]["priority"] = max(
                by_id[parent]["priority"], by_id[key]["priority"] + 1
            )
    return order


def host_required(package):
    """Anything outside the ordinary gate's coverage needs a pinned host oracle."""
    key = package["id"]
    if key == "lead:verification":
        return bool(set(package["verify"]) - {"targeted tests", "diff", "path scope"})
    return key not in {"lead:answer", "lead:implementation", "reviewer:final"}


def build(plan, catalog, advice=None):
    """Refine the approved route. Suggestions never grant rights, workers or slots."""
    routeplan.validate(plan)
    advice = advice or {}
    pool = routing.candidates(routing.execution_catalog(catalog))
    team = plan["team"]
    lead = {k: plan[k] for k in ("model", "effort")}
    spec = routing.execution_catalog(catalog)["models"].get(lead["model"], {})
    if (
        spec.get("t3") not in {"legacy", "current"}
        or spec.get("hidden")
        or lead["effort"] not in spec.get("efforts", ())
    ):
        raise ValueError("Lead selection is stale")
    slots = plan["parallelism"]
    if (
        team["solo"]
        or plan.get("solo")
        or plan.get("mode") == "eco"
        or plan.get("budget_low")
        or plan.get("sampled")
        or spec.get("multi_agent") != "v2"
        or plan.get("resources", {}).get("active_lanes", 0) is None
    ):
        slots = 1
    levels = list(semjudge.QUESTIONS["complexity"]["criteria"])
    level = advice.get("complexity")
    depth = max(plan["complexity"], levels.index(level) + 1 if level in levels else 1)
    expertise = advice.get("expertise")
    if not isinstance(expertise, str) or expertise not in DOMAINS:
        expertise = plan["role"]
    packages = []
    diagnostics = []
    blocked = ["policy"] if plan.get("blocked") or plan.get("conflict") else []
    writable = not plan["read_only"]
    require_review = writable and (
        "independent review" in plan["verification"]
        or plan.get("independent_review", False)
    )
    obligations = [a["index"] for a in plan.get("actions8f", []) if a["review_after"]]
    if obligations and not writable:
        require_review = True
        blocked.append("awaiting authorized revision")
    forbidden = set(plan.get("forbidden_roles", []))

    def add(
        key,
        kind,
        needs,
        skill,
        acceptance,
        verify,
        difficulty,
        *,
        step=None,
        write=False,
    ):
        selected = step or lead
        owner = selected.get("native", "lead")
        packages.append(
            {
                "id": key,
                "kind": kind,
                "needs": list(needs),
                "owner": owner,
                "profile": owner if step else plan["role"],
                "expertise": skill,
                "model": selected["model"],
                "effort": selected["effort"],
                "assignment": "native" if step else "lead",
                "suggested": _suggest(pool, difficulty, skill),
                "acceptance": acceptance,
                "verify": verify,
                "status": "pending",
                "write": write,
                "priority": 1,
            }
        )
        packages[-1]["host_required"] = host_required(packages[-1])
        return key

    def native(phase, needs):
        assigned = []
        for step in team["steps"]:
            if step["phase"] != phase:
                continue
            name = step["native"]
            available = pool.get(step["model"], {})
            if (
                slots < 2
                or name in forbidden
                or name not in (teams.START if phase == "start" else teams.AFTER)
                or step["effort"] not in available.get("efforts", ())
                or name == "reviewer"
                and routing.family_of(step["model"]) != "astra"
                or name == "reviewer"
                and step["effort"] != "high"
                or phase == "start"
                and len(assigned) >= slots - 1
            ):
                diagnostics.append(f"{name} unavailable within route limits")
                continue
            key = name if phase == "start" else name + ":final"
            skill = {"analyst": expertise, "visual": "frontend"}.get(name, name)
            post = phase == "after"
            add(
                key,
                "review" if post and name == "reviewer" else "inspection",
                needs if not post or not assigned else assigned[-1:],
                skill,
                step["purpose"],
                ["independent review"]
                if name == "reviewer" and post
                else ["observed findings"],
                2 if name == "scout" else max(3, depth),
                step=step,
            )
            assigned.append(key)
        return assigned

    helpers = native("start", [])
    supports = _supports(plan, advice, depth)
    if (
        helpers
        and not plan.get("routine")
        and (not supports or supports[0] in ("compatibility", "design", "validation"))
    ):
        supports.insert(0, "investigation")
    if not helpers and not team["steps"] and team.get("reason"):
        diagnostics.append(team["reason"])
    needs = []
    for work in supports:
        skill, goal, proof = SUPPORT[work]
        if work in ("compatibility", "design", "validation"):
            needs.extend(helpers)
            helpers = []
        needs = [
            add(
                "lead:" + work,
                "support",
                needs,
                skill,
                goal,
                [proof],
                min(depth, 3) if work == "investigation" else depth,
            )
        ]
    needs.extend(helpers)
    if not writable:
        add(
            "lead:answer",
            "answer",
            needs,
            expertise,
            "Resolve the requested goal from verified evidence. Report limitations and leave files unchanged.",
            plan["verification"].copy(),
            depth,
        )
    else:
        domains = list(dict.fromkeys(s for s in plan["specialists"] if s in DOMAINS))
        # Never infer new writable areas from a semantic hint. Separate only explicit
        # component boundaries. The default lead serializes their execution.
        split = [s for s in domains if s in ("frontend", "backend", "database")]
        if not plan.get("shared") or len(split) < 2 or plan.get("restricted"):
            split = [expertise]
        changes = []
        for skill in split:
            description = DOMAINS.get(
                skill, routing.PROFILES.get(skill, routing.PROFILES["engineer"])
            )
            changes.append(
                add(
                    "lead:implementation" if len(split) == 1 else "change:" + skill,
                    "implementation",
                    needs,
                    skill,
                    "Implement only the authorized changes. " + description,
                    ["focused checks"],
                    depth,
                    write=True,
                )
            )
        if len(changes) > 1:
            changes = [
                add(
                    "lead:integrate",
                    "integration",
                    changes,
                    "integrator",
                    "Reconcile the approved slices against frozen contracts and capture the integrated revision.",
                    ["combined diff", "contract comparison"],
                    depth,
                    write=True,
                )
            ]
        # A green pre-existing suite covers neither new tests nor a separate
        # requested output. Keep an evidence-only obligation per additional
        # instruction, never granting another writer or a broader destination.
        steps = plan.get("decision8c", {}).get("steps", ())
        extra = [
            i
            for i, step in enumerate(steps)
            if step["action"] == "execute" and not step.get("path_continuation")
        ][1:]
        if len(extra) > 32:
            blocked.append("too many independent outcomes to verify")
        else:
            outputs = [
                add(
                    f"lead:output:{i}",
                    "support",
                    changes,
                    "tester",
                    "Confirm this additional deliverable independently on the integrated revision.",
                    ["requested output for segment " + str(i)],
                    depth,
                )
                for i in extra
            ]
            if outputs:
                changes = outputs
        checks = [v for v in plan["verification"] if v != "independent review"]
        if "lead:measurement" in {p["id"] for p in packages}:
            checks.append("matched before and after measurements")
        if plan.get("visual"):
            checks.append("phone and desktop observations")
        final = add(
            "lead:verification",
            "verification",
            changes,
            "tester",
            "Run required checks on the combined revision and verify scope and acceptance.",
            checks,
            max(2, depth - 1),
        )
        after = native("after", [final])
        if require_review and "reviewer:final" not in after:
            blocked.append("missing independent review")
            diagnostics.append(
                "No eligible final reviewer. Self-approval cannot satisfy the gate."
            )
    _prioritize(packages)
    return {
        "plan_id": plan["plan_id"],
        "goal": plan["primary_goal"],
        "revision": 0,
        "integrated_revision": None,
        "slots": slots,
        "packages": packages,
        "verification": plan["verification"].copy(),
        "permission": plan["permission"],
        "require_review": require_review,
        "review_actions": obligations,
        "blockers": blocked,
        "diagnostics": diagnostics,
        "signals": [],
        "isolation_allowed": bool(
            writable
            and slots > 1
            and len([p for p in packages if p["kind"] == "implementation"]) > 1
            and not plan.get("restricted")
            and not team.get("requested")
            and not plan.get("requested_roles")
            and not forbidden
            and not blocked
            and not plan.get("limited")
            and not plan.get("agents_requested")
        ),
    }


def _disjoint(paths):
    """Compare canonical repo-relative ownership roots, including parent/child conflicts."""
    seen = []
    for path in paths:
        if not isinstance(path, str) or any(
            c in path for c in ("\\", ":", "\0", "*", "?", "[")
        ):
            raise ValueError("Invalid ownership path")
        parts = path.casefold().split("/")
        if any(s in ("", ".", "..", ".git") for s in parts):
            raise ValueError("Invalid ownership path")
        seen.append(parts)
    # A parent sorts immediately before its first descendant. Keep large
    # measured changesets subquadratic.
    seen.sort()
    for i, parts in enumerate(seen[1:]):
        if parts[: len(seen[i])] == seen[i]:
            raise ValueError("Overlapping ownership")


class Scheduler:
    """Single coordinator. Runtime supplies trusted lease decisions and measured evidence."""

    def __init__(self, graph):
        self.graph = deepcopy(graph)
        _prioritize(self.graph["packages"])
        self.nodes = {p["id"]: p for p in self.graph["packages"]}
        self._leases = {}
        self._actors = {}
        if any(
            p["write"]
            and (graph["permission"] != "write" or p["owner"] != "lead")
            or p["status"] != "pending"
            for p in self.nodes.values()
        ):
            raise ValueError("Expected a fresh lead-owned graph")

    def ready(self):
        """Return a conflict-free dispatch batch, counting running owners and reserving the lead."""
        g = self.graph
        if set(g["blockers"]) - {"missing independent review"}:
            return []
        busy = {p["owner"] for p in self.nodes.values() if p["status"] == "running"}
        result = []
        for p in sorted(self.nodes.values(), key=lambda p: -p["priority"]):
            if (
                p["status"] != "pending"
                or p["owner"] in busy
                or len(busy | {p["owner"], "lead"}) > g["slots"]
                or not all(self.nodes[k]["status"] == "done" for k in p["needs"])
            ):
                continue
            busy.add(p["owner"])
            result.append(deepcopy(p))
        return result

    @staticmethod
    def _evidence_task(lead, key, kind, work, needs):
        skill, goal, proof = SUPPORT[work]
        return {
            "id": key,
            "kind": kind,
            "host_required": True,
            "needs": needs,
            "owner": "lead",
            "assignment": "lead",
            "profile": lead["profile"],
            "model": lead["model"],
            "effort": lead["effort"],
            "suggested": None,
            "write": False,
            "expertise": skill,
            "acceptance": goal,
            "verify": [proof],
            "status": "pending",
            "priority": 1,
        }

    def refine(self, key, units):
        """Expand pending lead work with bounded, dependency-linked observations discovered in scope."""
        parent = self.nodes[key]
        if (
            parent["owner"] != "lead"
            or parent["status"] != "pending"
            or parent["kind"] not in ("support", "implementation", "answer")
            or self._leases
            or set(self.graph["blockers"]) - {"missing independent review"}
            or not isinstance(units, list)
            or not units
            or sum(p["kind"] == "discovery" for p in self.nodes.values()) + len(units)
            > 8
        ):
            raise ValueError("Invalid refinement target or limit")
        extra = {}
        for u in units:
            if (
                not isinstance(u, dict)
                or set(u) != {"id", "work", "needs"}
                or not isinstance(u["id"], str)
                or not REFERENCE.fullmatch(u["id"])
                or not isinstance(u["work"], str)
                or u["work"] not in SUPPORT
                or not isinstance(u["needs"], list)
                or len(u["needs"]) >= len(units)
                or not all(isinstance(d, str) for d in u["needs"])
                or len(set(u["needs"])) != len(u["needs"])
            ):
                raise ValueError("Invalid observation")
            name = "unit:" + u["id"]
            if name in extra or name in self.nodes:
                raise ValueError("Duplicate observation")
            needs = ["unit:" + d for d in u["needs"]]
            extra[name] = self._evidence_task(
                parent, name, "discovery", u["work"], needs
            )
        # Validate in isolation before touching live dependencies or priorities.
        order = _prioritize(list(extra.values()))
        leaves = set(extra)
        for p in extra.values():
            leaves.difference_update(p["needs"])
            if not p["needs"]:
                p["needs"] = parent["needs"].copy()
        parent["needs"] = sorted(leaves)
        at = self.graph["packages"].index(parent)
        self.graph["packages"][at:at] = [extra[k] for k in order]
        self.nodes.update(extra)
        _prioritize(self.graph["packages"])
        return self.graph

    def isolate(self, leases, catalog, roles, *, approved=False):
        """Bind pre-verified isolated worktrees. Never mint a lease or create a worktree."""
        g = self.graph
        changes = {k for k, p in self.nodes.items() if p["kind"] == "implementation"}
        if (
            approved is not True
            or not g["isolation_allowed"]
            or self._leases
            or set(leases) != changes
            or not changes
            or not all(
                self.nodes[k]["status"] == "pending"
                and all(
                    self.nodes[d]["status"] == "done" for d in self.nodes[k]["needs"]
                )
                for k in changes
            )
        ):
            raise ValueError("Unapproved or premature parallel editing")
        _disjoint(path for lease in leases.values() for path in lease["paths"])
        pool = routing.candidates(routing.execution_catalog(catalog))
        owners, trees, bases = set(), set(), set()
        for key, lease in leases.items():
            name, tree, base = lease["owner"], lease["tree"], lease["base"]
            role = roles.get(name, {})
            expected = (
                "ui_writer"
                if self.nodes[key]["expertise"] == "frontend"
                else "engineer"
            )
            if (
                not isinstance(lease["paths"], list)
                or not lease["paths"]
                or name in owners
                or tree in trees
                or not REFERENCE.fullmatch(tree)
                or not REVISION.fullmatch(base)
                or name != "lead"
                and (
                    name != expected
                    or role.get("native") != name
                    or role.get("effort")
                    not in pool.get(role.get("model"), {}).get("efforts", ())
                )
            ):
                raise ValueError("Invalid isolated assignment")
            owners.add(name)
            trees.add(tree)
            bases.add(base)
        if len(owners | {"lead"}) > g["slots"] or len(bases) != 1:
            raise ValueError("Capacity or base revision mismatch")
        self._leases = deepcopy(leases)
        for key, lease in leases.items():
            if lease["owner"] != "lead":
                role = roles[lease["owner"]]
                self.nodes[key].update(
                    assignment="isolated",
                    owner=role["native"],
                    profile=role["native"],
                    model=role["model"],
                    effort=role["effort"],
                )

    def start(self, key, actor):
        """Actor is a trusted stable, opaque runtime identity. Return the generation token."""
        if (
            not isinstance(actor, str)
            or not REFERENCE.fullmatch(actor)
            or key not in {p["id"] for p in self.ready()}
        ):
            raise ValueError("Package or actor unavailable")
        p = self.nodes[key]
        if self._actors.setdefault(actor, p["owner"]) != p["owner"]:
            raise ValueError("Actor ownership conflict")
        p.update(actor=actor, status="running")
        return self.graph["revision"]

    def finish(
        self, key, token, *, evidence, revision=None, tree=None, changed_paths=None
    ):
        """Record a trusted evidence reference. A package receipt cannot close the delivery gate."""
        g = self.graph
        p = self.nodes[key]
        if (
            token != g["revision"]
            or p["status"] != "running"
            or not isinstance(evidence, str)
            or not REFERENCE.fullmatch(evidence)
            or revision is not None
            and (not isinstance(revision, str) or not REVISION.fullmatch(revision))
        ):
            raise ValueError("Missing or stale receipt")
        if key in self._leases:
            lease = self._leases[key]
            if (
                tree != lease["tree"]
                or not isinstance(changed_paths, list)
                or not changed_paths
            ):
                raise ValueError("Missing ownership evidence")
            _disjoint(changed_paths)
            for path in changed_paths:
                if not any(
                    path == root or path.startswith(root + "/")
                    for root in lease["paths"]
                ):
                    raise ValueError("Change outside ownership")
        if p["write"]:
            if not revision:
                raise ValueError("Missing revision")
            if p["kind"] == "integration" or key == "lead:implementation":
                g["integrated_revision"] = revision
        elif (p["kind"] in ("verification", "review") or key.endswith(":final")) and (
            not revision or revision != g["integrated_revision"]
        ):
            raise ValueError("Stale revision")
        p.update(status="done", evidence=evidence, checked_revision=revision)

    def complete(self, gate=None, current_revision=None, *, issue="unverified"):
        """Require current verification.report plus verification.gate and completed receipts."""
        g = self.graph
        if (
            issue is not None
            or g["blockers"]
            or not gate
            or gate.get("exit_code") not in (0, None)
            or gate.get("checks") in ("fail", "partial")
            or gate.get("review") in ("fail", "missing")
            or any(p["status"] != "done" for p in self.nodes.values())
        ):
            return False
        if g["permission"] == "read":
            return gate.get("state") == "unchanged" and gate.get("changed") == 0
        return bool(
            current_revision
            and current_revision == g["integrated_revision"] == gate.get("revision")
            and gate.get("state") == "checked"
            and gate.get("checks") == "pass"
            and type(gate.get("changed")) is int
            and gate["changed"] > 0
            and gate.get("review") in ("na", "pass")
            and (
                not (g["require_review"] or gate.get("needs_review"))
                or gate["review"] == "pass"
                and self.nodes.get("reviewer:final", {}).get("actor")
                and self.nodes["reviewer:final"].get("checked_revision")
                == current_revision
                and bool(self.nodes["reviewer:final"].get("evidence"))
            )
        )

    def replan(self, signal, package_id=None):
        """After draining/cancelling workers, re-open affected descendants and add an evidence task."""
        if (
            signal not in RECOVERY
            and signal not in STOP
            or package_id is not None
            and package_id not in self.nodes
        ):
            raise ValueError("Unknown replan input")
        g = self.graph
        if set(g["blockers"]) - {"missing independent review"}:
            return g
        g["signals"].append(signal)
        g["revision"] += 1
        g["integrated_revision"] = None
        # Revoke isolation on every retry. A new authorization would require fresh
        # ownership information. Never reuse stale worktrees or widen edit rights.
        self._leases.clear()
        g["isolation_allowed"] = False
        if signal in STOP or g["revision"] > 2:
            g["blockers"].append(signal if signal in STOP else "replan limit")
            for p in self.nodes.values():
                if p["status"] == "running":
                    p["status"] = "cancelled"
            return g
        lead = next(p for p in self.nodes.values() if p["owner"] == "lead")
        target = {
            p["id"]
            for p in self.nodes.values()
            if p["kind"] in ("implementation", "answer") or p["status"] == "running"
        }
        if package_id:
            target.add(package_id)
        if signal in ("changed", "scope", "contracts"):
            target = set(self.nodes)
        affected = set(target)
        deps = {k: p["needs"] for k, p in self.nodes.items()}
        for k in TopologicalSorter(deps).static_order():
            if affected.intersection(deps[k]):
                affected.add(k)
        key = "reassess:" + str(g["revision"])
        task = self._evidence_task(lead, key, "reassessment", RECOVERY[signal], [])
        for k in affected:
            p = self.nodes[k]
            if p["assignment"] == "isolated":
                p.update(
                    assignment="lead",
                    profile=lead["profile"],
                    owner="lead",
                    model=lead["model"],
                    effort=lead["effort"],
                )
            p.update(status="pending")
            for field in ("evidence", "actor", "checked_revision"):
                p.pop(field, None)
            if not affected.intersection(deps[k]):
                p["needs"].append(key)
        self.nodes[key] = task
        g["packages"].insert(0, task)
        _prioritize(g["packages"])
        return g
