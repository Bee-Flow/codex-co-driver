"""Structural summaries only. Host checks never come from the tool payload."""

import json, math
from collections import Counter, defaultdict
from state8k import extract
from experiment import sanitize
from model import np, delta
from recount import source, L


def evidence(messages):
    batches = []
    stray = 0
    unresolved = set()
    for msg in messages:
        role = msg["role"]
        if role in ("assistant", "user"):
            batches.append((msg.get("tool_calls") or [], defaultdict(list)))
        elif role == "tool":
            if batches:
                batches[-1][1][msg.get("tool_call_id")].append(msg)
            else:
                stray += 1
    pending = conflict = unknown = failed = matched = 0
    last = []
    stale = 0
    for ix, (calls, results) in enumerate(batches):
        ids = Counter(c.get("id") for c in calls)
        bad = sum(
            len(a) for k, a in results.items() if not k or ids[k] != 1 or len(a) != 1
        )
        stray += bad
        rows = []
        checks = []
        for c in calls:
            k = c.get("id")
            if not k or ids[k] != 1 or len(results[k]) != 1:
                pending += 1
                continue
            r = results[k][0]
            args = str(c.get("function", {}).get("arguments") or "")
            content = str(r.get("content") or "")
            # Existing return-code parser. Failure signal only, never a trusted check.
            code = r.get("status")
            if type(code) != int:
                code = extract([dict(role="user", content=""), *sanitize([r])]).status
            matched += 1
            unknown += code is None
            failed += code not in (0, None)
            a, b = map(math.log1p, [len(args), len(content)])
            rows.append([a, b, a * b / 100, code is None, code not in (0, None)])
            if type(r.get("check")) is bool:
                checks.append((r.get("check_id", k), r["check"]))
        for key, passed in checks:
            if not passed:
                unresolved.add(key)
            elif (key, False) not in checks:
                unresolved.discard(key)
        conflict += int(len({p for _, p in checks}) > 1)
        if ix == len(batches) - 1:
            last = rows
        else:
            stale += len(rows)
    mean = np.mean(last, axis=0).tolist() if last else [0] * 5
    current = last[-1] if last else [0] * 5
    flags = dict(
        pending=pending,
        stray=stray,
        conflict=conflict,
        unresolved=len(unresolved),
        stale=stale,
        unknown=unknown,
        matched=matched,
    )
    return flags, [
        *mean,
        *current,
        failed / max(1, matched),
        unknown / max(1, matched),
        len(unresolved),
        pending,
        stray,
        conflict,
        bool(stale),
        bool(last),
    ]


def features(ms, z, previous):
    flags, v = evidence(ms)
    size = sum(len(m.get("content") or "") for m in ms)
    scope = sum(len(m.get("content") or "") for m in ms if m["role"] == "user")
    d = delta(z, previous)
    base = np.r_[v, math.log1p(scope), math.log1p(size), z[1157:1162]]
    return base, np.r_[base, d[-3:-1], d[len(z) + 773 : len(z) + 778]], flags


def dataset():
    rows, folds = source()
    D = []
    for i, r in enumerate(rows):
        with np.load(L / f"tmp/{i}.npz", allow_pickle=False) as f:
            assert f["key"].item() == r["id"]
            t, m, z = str(f["t"]), json.loads(str(f["m"])), f["z"]
        reset = (
            not i
            or r["instance_id"] != rows[i - 1]["instance_id"]
            or r["step_index"] != rows[i - 1]["step_index"] + 1
        )
        if not reset:
            before = rows[i - 1]["messages"]
            reset = r["messages"][: len(before)] != before or len(r["messages"]) <= len(
                before
            )
        prev = None if reset else D[-1]["z"]
        static, extra, flags = features(r["messages"], z, prev)
        D.append(
            dict(
                z=z,
                x=delta(z, prev),
                t=t,
                m=m,
                static=static,
                extra=extra,
                flags=flags,
                reset=reset,
            )
        )
    return rows, folds, D
