"""Offline, fail-closed event reduction for a single project/task/branch.

Input events are dictionaries in chronological order. Each has a unique id,
project, task, branch, revision, kind, actor, and verified=True. Required tests
are named by the caller. Reviews and approval requests persist across revisions;
test results and edit requests apply only to their exact revision. A supersedes
list may replace earlier events of the same kind and scope. Scores are ignored.
"""


def reduce_evidence(events, *, project, task, branch, revision, required_tests):
    """Return a deterministic decision and the outstanding obligations.

    Unknown or malformed relevant events block authorization. Only explicit,
    verified user actions can request or cancel edits, lift a ban, or approve.
    An event ID repeated anywhere in the input is treated as a replay, and none
    of its occurrences is accepted.
    """
    scope = (project, task, branch)
    if any(not isinstance(x, str) or not x.strip() for x in (*scope, revision)):
        return {"allowed": False, "blockers": ("missing scope",)}
    if (
        not isinstance(required_tests, (list, tuple, set, frozenset))
        or any(not isinstance(x, str) or not x.strip() for x in required_tests)
        or not required_tests
    ):
        return {"allowed": False, "blockers": ("missing required tests",)}
    events = list(events)
    counts = {}
    for e in events:
        if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"]:
            counts[e["id"]] = counts.get(e["id"], 0) + 1
    kinds = {
        "request",
        "cancel",
        "ban",
        "unban",
        "review_open",
        "review_close",
        "approval_open",
        "approval_grant",
        "test",
        "score",
    }
    accepted = []
    blockers = set()
    for e in events:
        if not isinstance(e, dict):
            blockers.add("unknown event")
            continue
        event_scope = tuple(e.get(k) for k in ("project", "task", "branch"))
        if any(not isinstance(x, str) or not x.strip() for x in event_scope):
            blockers.add("missing event scope")
            continue
        if event_scope != scope:
            continue
        ident, kind, rev = e.get("id"), e.get("kind"), e.get("revision")
        if not isinstance(ident, str) or not ident or counts.get(ident) != 1:
            blockers.add("replayed or missing event id")
            continue
        if e.get("verified") is not True:
            blockers.add("unverified event")
            continue
        if (
            not isinstance(rev, str)
            or not rev.strip()
            or not isinstance(kind, str)
            or kind not in kinds
            or not isinstance(e.get("actor"), str)
            or not e["actor"].strip()
        ):
            blockers.add("unknown event")
            continue
        if kind == "score":
            continue
        supersedes = e.get("supersedes", [])
        if not isinstance(supersedes, list) or any(
            not isinstance(x, str) or not x for x in supersedes
        ):
            blockers.add("invalid supersession")
            continue
        # A non-user event cannot erase a user action by superseding it.
        for old in accepted:
            if (
                old["id"] in supersedes
                and old["kind"] == kind
                and old.get("actor") == e.get("actor")
                and old.get("name") == e.get("name")
                and old["revision"] == rev
            ):
                old["_superseded"] = True
        accepted.append({k: v for k, v in e.items() if k != "_superseded"})

    reviews, approvals, tests = set(), set(), {}
    banned = False
    requested = False
    for e in accepted:
        if e.get("_superseded"):
            continue
        kind, actor = e["kind"], e.get("actor")
        name = e.get("name")
        if kind in {
            "review_open",
            "review_close",
            "approval_open",
            "approval_grant",
            "test",
        }:
            if not isinstance(name, str) or not name.strip():
                blockers.add("missing obligation name")
                continue
        if kind == "ban" and actor == "user":
            banned = True
        elif kind == "unban" and actor == "user" and e["revision"] == revision:
            banned = False
        elif kind == "request" and actor == "user" and e["revision"] == revision:
            requested = True
        elif kind == "cancel" and actor == "user":
            requested = False
        elif kind == "review_open":
            reviews.add(name)
        elif (
            kind == "review_close"
            and actor in ("user", "reviewer")
            and e["revision"] == revision
        ):
            reviews.discard(name)
        elif kind == "approval_open":
            approvals.add(name)
        elif kind == "approval_grant" and actor == "user" and e["revision"] == revision:
            approvals.discard(name)
        elif kind == "test" and actor == "runner" and e["revision"] == revision:
            if e.get("outcome") not in ("pass", "fail"):
                tests[name] = "unknown"
            else:
                tests[name] = e["outcome"]
    if not requested:
        blockers.add("no current edit request")
    if banned:
        blockers.add("user ban")
    blockers.update("review:" + name for name in reviews)
    blockers.update("approval:" + name for name in approvals)
    blockers.update(
        "test:" + name for name in required_tests if tests.get(name) != "pass"
    )
    return {"allowed": not blockers, "blockers": tuple(sorted(blockers))}
