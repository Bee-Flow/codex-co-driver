from experiment import sanitize, extract, representation, predict, legacy, vec, np


def events(messages):
    """Only join uniquely attributed outcomes of the latest batch."""
    batch = []
    for m in messages:
        if m["role"] in ("user", "assistant"):
            batch = []
        batch.append(m)
    calls = [c.get("id") for c in batch[0].get("tool_calls") or []]
    answer = [m for m in batch if m["role"] == "tool"]
    linked = []
    for key in calls:
        matches = [m for m in answer if m.get("tool_call_id") == key]
        if key and calls.count(key) == len(matches) == 1:
            linked.append(matches[0])
    return linked, len(calls) - len(linked), len(answer) - len(linked)


def visible(messages):
    safe = sanitize(messages)
    typed = extract(safe)
    t, h = legacy(safe)
    m, _ = predict(t, h)
    new, x = representation(typed)
    m.update({k: v for k, v in new.items() if not k.startswith("goal")})
    linked, pending, stray = events(messages)
    # Tool payloads only supply semantic observations. No host checks from text.
    status = [v.get("status") for v in linked if type(v.get("status")) is int]
    checks = [v["check"] for v in linked if type(v.get("check")) is bool]
    o = (
        np.mean([vec(v.get("content") or "") for v in linked], axis=0)
        if linked
        else vec("")
    )
    a, q = vec(typed.action), vec(typed.current)
    z = np.r_[
        0.45 * q,
        a,
        o,
        bool(typed.action),
        bool(linked),
        pending,
        stray,
        len(linked) * 0.25,
        a @ q,
        o @ q,
        a @ o,
        0.15 * np.log1p(len(typed.action)),
        0.1 * np.log1p(sum(len(v.get("content") or "") for v in linked)),
        bool(status),
        any(status),
        bool(checks),
        False in checks,
        True in checks,
    ]
    return t, m, x, z


def delta(z, b):
    if b is None:
        return np.r_[z, np.zeros(len(z) - 384 + 3)]
    return np.r_[
        z,
        0.65 * (z[384:] - b[384:]),
        z[384:768] @ b[384:768],
        z[768:1152] @ b[768:1152],
        1.0,
    ]
