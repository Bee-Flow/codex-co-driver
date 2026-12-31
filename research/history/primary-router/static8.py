"""Small static sites. No checkout mount, command discovery or project test code."""

import base64
import json
import os
import re
import stat
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import contracts8
import scheduler5

VERSION = "static-browser-v1"
LABEL = VERSION + " desktop/mobile interaction keyboard reduced-motion"
VISUAL = "Visual quality needs human review"
SPEC = "static.test.json"
HERE = Path(__file__).resolve().parent
MODULES = HERE.parent / "workflow-v5/node_modules"
HOME = Path.home()
NODE = HOME / ".local/share/fnm/node-versions/v22.23.5/installation/bin/node"
SHELL = HOME / ".cache/ms-playwright/chromium_headless_shell-1260"
FILE = re.compile(
    r"(?:[A-Za-z0-9_-]+/){0,5}[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:html|css|m?js|svg|png|jpe?g|webp|ico|woff2)"
)
MAX = 4 * 1024 * 1024


@dataclass(frozen=True)
class Suite:
    root: Path
    seal: str
    payload: bytes = field(repr=False)
    oracle: bool


@dataclass(frozen=True)
class _Receipt:
    seal: str
    revision: str
    version: str
    failure: str | None = None


def valid(job, evidence, db, *, failed=False):
    import adapter8

    proof = adapter8.gate_proof(db, job)
    if failed:
        receipt = evidence.get("static8")
        return bool(
            proof
            and isinstance(receipt, _Receipt)
            and receipt.failure
            and receipt
            == _Receipt(proof[1], evidence.get("revision"), VERSION, receipt.failure)
            and evidence.get("commands")
            == [VERSION + " failed " + receipt.failure, VISUAL]
            and evidence.get("checks") == "fail"
            and evidence.get("exit_code") == 1
        )
    return bool(
        proof
        and evidence.get("commands") == [LABEL, VISUAL]
        and evidence.get("static8")
        == _Receipt(proof[1], evidence.get("revision"), VERSION)
        and evidence.get("checks") == "pass"
        and evidence.get("exit_code") == 0
    )


def _git(root, *args, data=None):
    return subprocess.check_output(
        ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        input=data,
        env={
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_NO_REPLACE_OBJECTS": "1",
        },
        timeout=3,
        stderr=subprocess.DEVNULL,
    )


def _source(root, name, budget):
    # Descend by file descriptor. Never follow a link, including a parent directory.
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in name.split("/"):
            nxt = os.open(part, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > budget:
            raise ValueError
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(st.st_size + 1)
        if len(raw) != st.st_size or os.fstat(fd).st_ctime_ns != st.st_ctime_ns:
            raise ValueError
        return raw
    finally:
        os.close(fd)


def _original(root, head, base, name, raw):
    if name in base or not re.fullmatch("[a-f0-9]{40,64}", head):
        raise ValueError
    oid = _git(root, "ls-tree", head, "--", name).split()
    if (
        len(oid) != 4
        or oid[:2] != [b"100644", b"blob"]
        or oid[3] != name.encode()
        or oid[2] != _git(root, "hash-object", "--stdin", data=raw).strip()
    ):
        raise ValueError


def _expect(root, head, base):
    # Use only a bounded declarative assertion present in the original commit.
    raw = _source(root, SPEC, 2048)
    _original(root, head, base, SPEC, raw)
    exp = json.loads(raw)
    if (
        not isinstance(exp, dict)
        or set(exp) != {"button", "output", "before", "after"}
        or not all(
            isinstance(v, str) and v.strip() == v and 0 < len(v) <= 120
            for v in exp.values()
        )
        or not all(
            re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", exp[k]) for k in ("button", "output")
        )
        or exp["before"] == exp["after"]
        or exp["button"] == exp["output"]
    ):
        raise ValueError
    return exp


def plan(root, paths, base, head, policy):
    if (
        not paths
        or not policy.get("bound8")
        or policy.get("writable") != 1
        or not all(FILE.fullmatch(p) for p in paths)
        or not any(p.endswith((".html", ".css", ".js", ".mjs")) for p in paths)
        or os.path.lexists(root / "package.json")
    ):
        return None
    try:
        c = contracts8.Contract.decode(*policy["bound8"])
        if (
            c.method != "t3"
            or not c.writable
            or c.write_scope not in ("focused", "project")
            or c.requested is not True
            or c.check_paths(paths) is not True
            or "verification" not in c.deliverables
            or set(c.limits)
            & {
                "conflict",
                "execute_attachment",
                "no_tests",
                "no_browser",
                "no_execution",
            }
        ):
            return None
        raw = _git(
            root, "ls-files", "-z", "-v", "--cached", "--others", "--exclude-standard"
        )
        if len(raw) > 65536:
            return None
        # Only inferred output paths distinguish ancillary reads from writes.
        # An explicit allow-list or any exclusion keeps the original strict check.
        support = bool(
            c.paths and not c.exclusions and "inferred_outputs8c" in c.limits
        )
        names = []
        for entry in raw.decode().strip("\0").split("\0"):
            name = entry[2:]
            if not FILE.fullmatch(name):
                continue
            if entry[:2] not in ("H ", "? ") or "node_modules" in name.split("/"):
                return None
            names.append(name)
        if (
            not set(paths) <= set(names)
            or "index.html" not in names
            or len(names) > 80
            or (not support and c.check_paths(names) is not True)
        ):
            return None
        expect = None
        if os.path.lexists(root / SPEC):
            if not support and c.check_paths([SPEC]) is not True:
                return None
            expect = _expect(root, head, base)
        files = {}
        remaining = MAX
        for name in sorted(names):
            data = _source(root, name, remaining)
            if support and name not in paths:
                _original(root, head, base, name, data)
            remaining -= len(data)
            files[name] = base64.b64encode(data).decode()
        payload = json.dumps(
            {"files": files, "expect": expect, "changed": sorted(paths)}
        ).encode()
        return Suite(root, c.seal, payload, expect is not None)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        subprocess.SubprocessError,
    ):
        return None


def _check(payload, cpu):
    cmd = [
        "/usr/bin/nice",
        "-n",
        "10",
        "/usr/bin/taskset",
        "-c",
        str(cpu),
        "/usr/bin/bwrap",
        "--unshare-all",
        "--new-session",
        "--die-with-parent",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--size",
        "268435456",
        "--tmpfs",
        "/tmp",
        "--chdir",
        "/tmp",
    ]
    for source, dest in [
        (Path("/usr"), "/usr"),
        (Path("/etc/fonts"), "/etc/fonts"),
        (NODE, "/tool/node"),
        (SHELL, "/browsers/" + SHELL.name),
        (MODULES / "playwright", "/tool/node_modules/playwright"),
        (MODULES / "playwright-core", "/tool/node_modules/playwright-core"),
        (HERE / "static8.cjs", "/tool/test.cjs"),
    ]:
        if source.resolve(strict=True) != source:
            raise ValueError
        cmd += ["--ro-bind", str(source), dest]
    cmd += ["--", "/tool/node", "/tool/test.cjs"]
    run = subprocess.run(
        cmd,
        cwd="/",
        env={
            "PATH": "/usr/bin",
            "HOME": "/tmp",
            "PLAYWRIGHT_BROWSERS_PATH": "/browsers",
            "LANG": "C.UTF-8",
        },
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=25,
        check=True,
    )
    return run.stdout.strip()


def run(suite, revision, result):
    start = time.monotonic()
    result.update(commands=[VERSION + " incomplete", VISUAL], checks="incomplete")
    try:
        if not re.fullmatch("[a-f0-9]{24}", revision):
            raise ValueError
        with scheduler5.lease(
            suite.root,
            contracts8.digest(suite.seal + revision),
            interactive=True,
            timeout=5,
            want=1,
        ) as ticket:
            status = _check(suite.payload, ticket["cpus"][0])
        if status == b"pass" and suite.oracle:
            result.update(
                checks="pass",
                commands=[LABEL, VISUAL],
                exit_code=0,
                fresh7=VERSION,
                static8=_Receipt(suite.seal, revision, VERSION),
            )
            return ""
        if status == b"partial":
            result.update(checks="partial", exit_code=0)
            gap = "untested changes" if suite.oracle else "no independent expectation"
            result["commands"] = [VERSION + " partial coverage: " + gap, VISUAL]
            return ""
        if status in (b"layout", b"motion", b"interaction", b"keyboard", b"resources"):
            result.update(
                checks="fail",
                exit_code=1,
                commands=[VERSION + " failed " + status.decode(), VISUAL],
                static8=_Receipt(suite.seal, revision, VERSION, status.decode()),
            )
            return "Isolated browser check failed (" + status.decode() + ")."
    except (OSError, ValueError, subprocess.SubprocessError, TimeoutError):
        pass
    finally:
        result["seconds"] = round(time.monotonic() - start, 3)
    return "Isolated browser unavailable. Automatic coverage is unverified."
