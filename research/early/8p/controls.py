import sys, json

sys.path.insert(0, ".")
from dataclasses import replace
from shared import init_eval
from decision import State, point, Workers, decide, session


def healthy(d):
    return not d["error"] and all(d["steps"][k]["calls"] for k in "VWR")


def controls():
    init_eval()
    w = Workers()
    examples = {}
    try:
        s = State(
            goal="Keep the unit tests running.",
            last="Check the result.",
            previous=3,
            turns=7,
            tokens=10000,
            warmth=1.0,
        )
        probes = [
            replace(s, history=(("apply_patch", False, "done"),)),
            replace(
                s,
                previous=0,
                warmth=0.0,
                failures=(("build", 1),),
                conflict=True,
                dependencies=("consumer",),
                history=(("pytest", True, "failure"),),
            ),
            replace(s, previous=1, warmth=0.0),
        ]
        for index, (text, state) in enumerate(
            zip(
                [
                    "Continue.",
                    "Please fix the test.",
                    "How many letters are in this sentence?",
                ],
                probes,
            )
        ):
            x = point(text, state)
            full = decide(x, "P", w)
            print(
                index,
                full["error"],
                full["b"],
                [
                    (k, d["kind"], d["after"], d["why"])
                    for k, d in full["steps"].items()
                ],
                flush=True,
            )
            assert healthy(full)
            for k in "VWR":
                ab = decide(x, "BVWR".replace(k, ""), w)
                if ab["q"] != full["q"]:
                    assert ab["key"] == full["key"] and not ab["error"]
                    examples[k] = dict(index=index, full=full, without=ab)
        print(examples.keys(), flush=True)
        for k in "VWR":
            w.live[k].terminate()
            w.live[k].wait()
            fail = decide(x, "P", w)
            assert (
                fail["error"].startswith(k + ":")
                and not healthy(fail)
                and fail["q"] == x.state.previous
            )
            examples["fail" + k] = fail
            if k != "R":
                dead = w.live.pop(k)
                dead.stdin.close()
                dead.stdout.close()
        flow = {}
        for name, change in [
            ("warm", {}),
            ("cold", dict(warmth=0)),
            ("recent", dict(switches=6)),
            ("active", dict(active=True)),
            ("bound", dict(bound=True)),
            ("release", dict(release=True)),
        ]:
            payload = session(replace(x, state=replace(s, **change)), 2, 0.55)
            r = w.send("V", payload)
            flow[name] = dict(input=payload, trace=r["output"])
        assert [v["trace"]["SelectedModel"] for v in flow.values()] == [
            "Astra",
            "Sol",
            "Astra",
            "Astra",
            "Astra",
            "Sol",
        ]
        assert (
            flow["recent"]["trace"]["CandidateTraces"]["Sol"]["SwitchHistoryPenalty"]
            > 0
        )
        assert flow["warm"]["trace"]["CandidateTraces"]["Sol"]["PrefixCachePenalty"] > 0
        examples["session"] = flow
        stage = []
        for history in [
            [],
            [("apply_patch", False, "ok")],
            [("save", False, "ok"), ("verify", False, "passed")],
            [("pytest", True, "failed")] * 3,
            [
                ("pytest", True, "failed"),
                ("edit", False, "saved"),
                ("cargo_test", False, "passed"),
            ],
        ]:
            stage.append(
                w.send("W", dict(goal="Fix it", text="Continue", history=history))
            )
        examples["stage"] = stage
        assert stage[1]["output"]["evidence"]["source"] == "dimensions"
        assert stage[0]["output"]["evidence"]["source"] == "fall_open"
        assert set("VWR") <= examples.keys()
        return examples
    finally:
        w.close()


if __name__ == "__main__":
    json.dump(controls(), open("controls.json", "w"))
