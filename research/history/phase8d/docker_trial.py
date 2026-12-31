import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.resolve()))
from adapter import HERE, attempt, freeze, route
from cases import cases, initial
from guarded import Guarded, empty
from pilot import DISK, STUDIO

env = {
    "HOME": str(Path.home()),
    "PATH": os.environ["PATH"],
    "LANG": "C.UTF-8",
    "PYTHONDONTWRITEBYTECODE": "1",
}
node = ["node", "--experimental-strip-types"]


def preflight(path):
    data = json.loads(subprocess.check_output([sys.executable, "-IB", DISK, path]))
    print(path, data["status"], flush=True)
    if data["status"] == "unknown":
        subprocess.run(["df", "-h", path], check=True)
        subprocess.run(["btrfs", "filesystem", "usage", path], check=False)
        mount = subprocess.check_output(
            ["findmnt", "-nro", "TARGET", "-T", path], text=True
        ).strip()
        assert mount != str(path)
        subprocess.run(["btrfs", "filesystem", "usage", mount], check=True)
        data = json.loads(subprocess.check_output([sys.executable, "-IB", DISK, mount]))
        print(mount, data["status"])
    assert data["status"] in ["ok", "watch"]


def prepare(root):
    tasks = []
    for i in [0, 3, 1]:
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "parse.py").write_text(initial["py"]["parse.py"])
            prompt = cases["py"][i]
            p = route(prompt, base)
            assert (
                not p["write"] and not p["after"] and len(p["start"]) == len(tasks) + 1
            )
            tasks.append(dict(id="py" + str(i), prompt=prompt, **p))
            stack = Guarded(d, len(tasks))
            stack.compose("config", "--quiet")
    data = json.dumps(tasks)
    (root / "plans.json").write_text(data)
    jobs = json.loads(
        subprocess.check_output(
            [*node, HERE / "bridge.mjs"], input=data, text=True, env=env
        )
    )
    assert list(map(len, jobs)) == [1, 2, 3]
    (root / "jobs.json").write_text(json.dumps(jobs, indent=2))
    return data


def execute(root, label, cmd, data, limit):
    d = root / label
    d.mkdir()
    shutil.copyfile(HERE / "guarded.py", d / "native_runtime.py")
    (d / "native_mcp.py").symlink_to(STUDIO / "native_mcp.py")
    started = time.monotonic()
    with (d / "output.log").open("w") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=d,
            env=env,
            stdin=subprocess.PIPE,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            proc.communicate(data, timeout=limit)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(100)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            if (d / "owned").exists():
                project = (d / "owned").read_text()
                if not empty(project):
                    raise RuntimeError("Check remaining resources for " + project)
            closed = list(d.glob("*.closed"))
            assert all(empty(f.read_text()) for f in closed)
            print(
                label,
                proc.returncode,
                len(closed),
                round(time.monotonic() - started, 2),
                flush=True,
            )
        assert proc.returncode == 0 and len(closed) == (3 if label == "bridge" else 7)


def main():
    assert __debug__
    root = attempt("native")
    print(root, flush=True)
    freeze()
    data = prepare(root)
    if sys.argv[1:] == ["--offline"]:
        return
    assert not sys.argv[1:]
    assert (
        subprocess.check_output(
            ["docker", "context", "show"], env=env, text=True
        ).strip()
        == "default"
    )
    info = subprocess.run(
        ["docker", "info", "--format", "{{.DockerRootDir}}"],
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )
    if info.returncode:
        (root / "blocked.txt").write_text(info.stderr)
        sys.exit(info.stderr)
    paths = [HERE, "/tmp", info.stdout.strip()]
    for path in paths:
        preflight(path)
    try:
        fixture = (STUDIO / "native.integration.mjs").read_text()
        field = "agents: nativeAgents(policy),"
        assert fixture.count(field) == 2
        fixture = fixture.replace(field, field + " count: policy.peers,")
        fixture = fixture.replace(
            'pid: "test-project",', 'pid: "test-project", base: "initial",'
        )
        fixture = fixture.replace('from "./', 'from "' + STUDIO.as_uri() + "/")
        local = root / "integration.mjs"
        local.write_text(fixture)
        execute(root, "stock", [*node, local], "", 3000)
        execute(
            root,
            "bridge",
            [*node, HERE / "bridge.mjs", "--native-readonly"],
            data,
            1500,
        )
    finally:
        for path in paths:
            preflight(path)


if __name__ == "__main__":
    main()
