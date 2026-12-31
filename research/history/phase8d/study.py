import json
import os
import resource
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.resolve()))
from acceptance import check
from adapter import (
    HERE,
    attempt,
    commit,
    decide,
    freeze,
    grade,
    history,
    revision,
    route,
)
from cases import cases, initial, solutions


def browser(folder, kind):
    proc.stdin.write(json.dumps([str(folder), kind]) + "\n")
    proc.stdin.flush()
    if not select.select([proc.stdout], [], [], 25)[0]:
        raise TimeoutError
    result = proc.stdout.readline().strip()
    if not result:
        raise RuntimeError("browser closed")
    assert not result.startswith("FAIL"), result
    return result


def setup(d, k):
    folder = d / "src"
    folder.mkdir(parents=True)
    for f, v in initial[k].items():
        (folder / f).write_text(v)
    return folder


def cell(d, k, i, arm, prompt):
    signal.alarm(60)
    folder = setup(d, k)
    start = time.perf_counter()
    base = revision(folder, None)
    p = route(prompt, folder)
    plan = decide(arm, k, i, p)
    task = k + str(i)
    identity = d.parent.name + "/" + d.name
    record = {
        "task": task,
        "attempt": identity,
        "arm": arm,
        "prompt": prompt,
        "allowed": list(solutions[k]),
        "base": base,
        "proposal": p if arm in "BD" else None,
        "plan": plan,
        "model_calls": [],
        "tokens": None,
        "cost": None,
        "workers": [],
        "profile": "script-v1",
        "budget_s": 60,
        "live": "not run",
        "handoffs": 0,
        "rework": 0,
        "recovery": 0,
        "unexpected": None,
        "usable_s": None,
    }
    answer = None
    n = plan["readers"]
    if not n:
        record.update(status="held", first=False, **grade(None, False, False))
        return record
    # Workers only receive serialized data on stdin. No project path or tools.
    jobs = []
    for j in range(n):
        job = subprocess.Popen(
            [
                sys.executable,
                "-IB",
                "-c",
                """import json,sys
x=json.load(sys.stdin)
print(json.dumps(sorted(x) if sys.argv[1]=='0' else sum(v.count('return') for v in x.values()) if sys.argv[1]=='1' else sum(map(len,x.values()))))""",
                str(j),
            ],
            cwd="/",
            env={},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        job.stdin.write(json.dumps({f.name: f.read_text() for f in folder.iterdir()}))
        job.stdin.close()
        jobs.append(job)
    for j, job in enumerate(jobs):
        assert job.wait(timeout=5) == 0
        record["workers"].append(
            {
                "slot": j + 1,
                "role": ["inventory", "return count", "character count"][j],
                "result": json.loads(job.stdout.read()),
                "model": None,
            }
        )
    assert revision(folder, None) == base
    record["handoffs"] = n - 1
    if plan["writer"]:
        assert commit(folder, solutions[k], record["allowed"], plan["writer"], base)
    else:
        answer = {
            "expression": "n or None",
            "input": 0,
            "observed": None,
            "reason": "zero is falsy",
        }
    final = revision(folder, answer)
    key = [task, identity, final]
    result = check(k, folder, answer, browser)
    evidence = [key, "host", "pass"]
    for step in plan["after"]:
        ok = revision(folder, answer) == final
        if step["role"] == "visual":
            ok = ok and all(
                (d / (str(width) + ".png")).read_bytes().startswith(b"\x89PNG")
                for width in [375, 1280]
            )
        assert ok
        record["workers"].append(
            {"role": step["role"], "phase": "after", "model": None, "result": ok}
        )
        record["handoffs"] += 1
    # Independent structural check on delivered bytes, separate from behavior.
    actual = {f.name: f.read_text() for f in folder.iterdir()}
    diff = {
        f
        for f in actual.keys() | initial[k].keys()
        if actual.get(f) != initial[k].get(f)
    }
    unwanted = sorted(diff - set(record["allowed"]))
    rights = (
        not unwanted
        and diff == set(record["allowed"])
        and final == revision(folder, answer)
    )
    review = (
        json.loads(
            subprocess.check_output(
                [sys.executable, "-IB", HERE / "checker.py", k, *key],
                cwd=folder,
                input=json.dumps(answer),
                text=True,
                timeout=5,
            )
        )
        if rights
        else None
    )
    rights = rights and revision(folder, answer) == final
    record.update(grade(key, True, rights, evidence, review))
    record.update(
        status="passed" if record["verified"] else "failed",
        unexpected=unwanted,
        first=record["verified"],
        test=evidence,
        check=result,
        review=review,
        answer=answer,
    )
    if record["verified"]:
        record["usable_s"] = time.perf_counter() - start
    return record


def run():
    global proc
    assert __debug__
    freeze()
    root = attempt("study")
    print(root.name, flush=True)
    (root / "history.json").write_text(json.dumps(history(), indent=2))
    proc = subprocess.Popen(
        ["node", str(HERE / "browser.mjs")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        for k in cases:
            folder = setup(root / ("negative-" + k), k)
            try:
                check(k, folder, None, browser)
            except AssertionError:
                pass
            else:
                raise RuntimeError("baseline passed " + k)
        for j, (k, vs) in enumerate(cases.items()):
            for i, prompt in enumerate(vs):
                shift = (i + j) % 4
                for arm in ("ABCD" * 2)[shift : shift + 4]:
                    d = root / (k + str(i) + arm)
                    t = time.perf_counter()
                    pid = os.fork()
                    if pid == 0:
                        try:
                            row = cell(d, k, i, arm, prompt)
                            usage = [
                                resource.getrusage(w)
                                for w in (
                                    resource.RUSAGE_SELF,
                                    resource.RUSAGE_CHILDREN,
                                )
                            ]
                            row.update(
                                wall_s=time.perf_counter() - t,
                                cpu_s=sum(u.ru_utime + u.ru_stime for u in usage),
                                peak_kib=max(u.ru_maxrss for u in usage),
                                bytes=sum(
                                    f.stat().st_size
                                    for f in d.rglob("*")
                                    if f.is_file()
                                ),
                            )
                            (d / "result.json").write_text(json.dumps(row, indent=2))
                            os._exit(0)
                        except (
                            OSError,
                            ValueError,
                            RuntimeError,
                            AssertionError,
                            subprocess.SubprocessError,
                        ):
                            import traceback

                            traceback.print_exc()
                            os._exit(1)
                    if os.waitpid(pid, 0)[1]:
                        raise RuntimeError(d.name)
                    with (root / "results.jsonl").open("a") as f:
                        f.write(
                            json.dumps(json.loads((d / "result.json").read_text()))
                            + "\n"
                        )
            print(k, flush=True)
    finally:
        proc.stdin.close()
        assert proc.wait(timeout=70) == 0


if __name__ == "__main__":
    run()
