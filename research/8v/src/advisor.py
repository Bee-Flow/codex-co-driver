"""Offline context advisor. Listening and authorization are distinct.

The caller supplies trustworthy scope and event metadata. No file write path.
An explicit thread binding is a host fact, never a guess made by the model.
"""

from pathlib import Path
import numpy as np
from engine import Reader, Search, rerank
from evidence_v import reduce_evidence
from dataclasses import dataclass


@dataclass(frozen=True)
class Record:
    project: str
    branch: str
    revision: str
    task: str
    prior: str
    fact: str

    @property
    def text(self):
        return self.prior + " " + self.fact


def scoped(records, project, branch, revision, task=None):
    if not all(isinstance(s, str) and s.strip() for s in (project, branch, revision)):
        return []
    if task is not None and (not isinstance(task, str) or not task.strip()):
        return []
    return [
        r
        for r in records
        if (r.project, r.branch, r.revision) == (project, branch, revision)
        and r.task
        and r.prior.strip()
        and r.fact.strip()
        and (task is None or r.task == task)
    ]


def suggestion(
    reader,
    mode,
    current,
    records,
    *,
    project,
    branch,
    revision,
    task=None,
    events=(),
    tests=(),
    threshold=0.0,
):
    result = {"action": "hold", "can_write": False, "advisory_only": True}
    if not current.strip():
        return dict(result, reason="missing question")
    selected = scoped(records, project, branch, revision, task)
    if not selected:
        return dict(result, reason="missing applicable context")
    if task and len(selected) > 1:
        return dict(result, reason="resolve concurrent records first")
    try:
        if not task:
            dv = reader.dense([r.text for r in selected])
            qv = reader.dense([current], True)[current]
            selected.sort(key=lambda r: -float(dv[r.text] @ qv))
        r = selected[0]
        margin = float(reader.score(mode, [(r.prior, r.fact, current)])[0, 0])
    except (ValueError, AssertionError):
        return dict(result, reason="unsupported context")
    result.update(
        selected_task=r.task, edit_signal=bool(margin > threshold), margin=margin
    )
    if not task:
        return dict(result, reason="unbound task, suggested context only")
    checks = reduce_evidence(
        events,
        project=project,
        task=task,
        branch=branch,
        revision=revision,
        required_tests=tests,
    )
    result["blockers"] = checks["blockers"]
    if checks["allowed"] and result["edit_signal"]:
        result["action"] = "suggest local edit"
    return result
