import collections, json


def ok(p, t):
    return p in {"S": (0, 1), "D": (2,), "A": (3,)}.get(t, (t,))


def measure(seq):
    c = collections.Counter()
    for episode in seq:
        prev = None
        mistake = None
        for i, (p, t, forced, new) in enumerate(episode):
            if new:
                prev = mistake = None
            hit = ok(p, t)
            if not forced:
                c["auto"] += 1
                c["hit"] += hit
                if prev:
                    b, u, manual = prev
                    c["follow"] += 1
                    c["followhit"] += hit
                    if p >= 0 and b >= 0:
                        c["extra"] += b != p and ok(b, t)
                    if not manual:
                        c["edges"] += 1
                        if p >= 0 and b >= 0:
                            c["switch"] += p != b
                            c["model"] += (p == 3) != (b == 3)
                            c["modelOnly"] += {b, p} == {2, 3}
                            c["effortOnly"] += p != b and max(p, b) < 3
                            c["holds"] += b == p
                            c["goodHold"] += b == p and hit
                        if u != t:
                            up = (
                                ("SDA".index(t) > "SDA".index(u))
                                if type(t) == str
                                else t > u
                            )
                            c["required"] += 1
                            c["destination"] += hit
                            c["both"] += hit and ok(b, u)
                            c["up" if up else "down"] += 1
                            c["correctUp" if up else "correctDown"] += hit and ok(b, u)
                            c["miss"] += not hit
                            c["stuck"] += p == b
                if hit and mistake != None:
                    c["recoveries"] += 1
                    c["recoveryTurns"] += i - mistake
                    mistake = None
                if not hit and mistake == None:
                    mistake = i
            prev = p, t, forced
        if mistake != None:
            c["unresolved"] += 1
    return dict(c)


def old():
    from runner import RANK

    rows = {
        (x, i): r for a, x, i, r in map(json.loads, open("../raw.jsonl")) if a == "J2"
    }
    return {(x, i): dict(r, rank=RANK.index(r["pair"])) for (x, i), r in rows.items()}


def local(data):
    return measure(
        [
            [
                (
                    data[x["id"], i]["rank"],
                    t["level"],
                    bool(t.get("manual")),
                    t.get("new"),
                )
                for i, t in enumerate(x["turns"])
            ]
            for x in map(json.loads, open("../local.jsonl"))
            if x["kind"] != "nl"
        ]
    )


if __name__ == "__main__":
    result = local(old())
    print(result)
    assert [
        result[k]
        for k in [
            "hit",
            "auto",
            "followhit",
            "follow",
            "destination",
            "required",
            "both",
            "extra",
        ]
    ] == [301, 329, 150, 158, 34, 36, 31, 5]
