"""Foreground, explicitly approved local checks. Never auto-discover commands to run."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import capacity  # noqa: F401 - compatibility with checks.capacity instrumentation
import discovery
import runtime6
import scheduler5

TTL = 300
MAX_RECORDS = 128
MAX_INPUT_BYTES = 128 * 1024**2
PRIVATE = re.compile(
    r"API[-_ ]?KEY|TOKEN|PASSWORD|PASSPHRASE|SECRET|CREDENTIAL|AUTH|PRIVATE_KEY|ACCESS_KEY|"
    r"PROXY|DATABASE_URL|^PGPASS|^(SSH|GIT|OPENAI|CODEX|ANTHROPIC|AWS|AZURE|GEMINI)_",
    re.IGNORECASE,
)
GATE = re.compile(
    r"(?:^|[-_:.])(ci|verify|mandatory|required|full|gate|release|final|pre-commit|pre-push|check-all)(?:$|[-_:.])",
    re.IGNORECASE,
)
TOOLCHAINS = (
    "python",
    "python3",
    "node",
    "go",
    "rustc",
    "cargo",
    "gcc",
    "clang",
    "java",
)


def _environment(cwd, offline=False):
    env = {k: v for k, v in os.environ.items() if not PRIVATE.search(k)}
    env.update(PWD=str(cwd), GIT_TERMINAL_PROMPT="0")
    if offline:
        env.update(
            GOTOOLCHAIN="local",
            GOPROXY="off",
            CARGO_NET_OFFLINE="true",
            UV_OFFLINE="1",
            PIP_NO_INDEX="1",
            npm_config_offline="true",
            COREPACK_ENABLE_NETWORK="0",
            HF_HUB_OFFLINE="1",
        )
    return env


def _git(cwd, env, *args):
    result = subprocess.run(
        ["/usr/bin/git", "--no-optional-locks", "rev-parse", *args],
        env=env,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=False,
    )
    return (
        os.fsdecode(result.stdout).removesuffix("\n")
        if result.returncode == 0
        else None
    )


def _workspace(cwd, env):
    info = _git(
        cwd, env, "--path-format=absolute", "--show-toplevel", "--git-common-dir"
    )
    if info is None:
        # Ignore empty .git directories on shared temp mounts, but fail closed on
        # unresolved worktree markers rather than bypassing an existing scheduler.
        markers = (p / ".git" for p in (cwd, *cwd.parents))
        if not any(
            p.is_file() or p.is_symlink() or (p / "HEAD").exists() for p in markers
        ):
            return cwd, None
    if not info or info.count("\n") != 1:
        raise ValueError("Cannot establish the Git worktree and scheduler.")
    root, common = info.split("\n")
    return Path(root).resolve(), Path(common).resolve()


def _executable(cwd, name, env):
    search = os.pathsep.join(str(cwd / p) for p in os.get_exec_path(env))
    path = shutil.which(str(cwd / name) if "/" in name else name, path=search)
    if path is None:
        return None
    executable = Path(path)
    st = executable.stat()
    return (
        executable,
        executable.resolve(),
        st.st_dev,
        st.st_ino,
        st.st_size,
        st.st_ctime_ns,
    )


def _digest(value):
    return hashlib.sha256(os.fsencode(repr(value))).hexdigest()


def _dependencies(root, common, env):
    """A declared-input check is never reusable across staged or dirty code changes."""
    paths = set()
    config = (
        "Makefile",
        "Dockerfile",
        ".env",
        "package.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "package-lock.json",
        "bun.lock",
        "go.sum",
        "go.mod",
        "go.work",
        "uv.lock",
        "pyproject.toml",
        "requirements.txt",
        "pytest.ini",
        "tsconfig.json",
        "Cargo.lock",
        "Cargo.toml",
        ".tool-versions",
        ".nvmrc",
        ".python-version",
    )
    key = []
    if common:
        for args in (
            ["ls-files", "-s", "-v", "-z"],
            [
                "status",
                "-z",
                "--porcelain=v1",
                "--no-renames",
                "--untracked-files=normal",
            ],
        ):
            raw = subprocess.check_output(
                [
                    "/usr/bin/git",
                    "--no-optional-locks",
                    "-c",
                    "core.fsmonitor=false",
                    *args,
                ],
                cwd=root,
                env=env,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            if len(raw) > 8 * 1024**2:
                raise ValueError("Index over cache budget")
            if args[0] == "ls-files":
                # Git status can omit modifications to assumed-unchanged or
                # sparse files. Cache only ordinary, fully merged entries.
                if any(
                    not entry.startswith(b"H ")
                    or not entry.partition(b"\t")[0].endswith(b" 0")
                    for entry in raw.split(b"\0")
                    if entry
                ):
                    raise ValueError("Incomplete index")
                key.append(hashlib.sha256(raw).digest())
            else:
                for line in raw.split(b"\0"):
                    if not line:
                        continue
                    name = os.fsdecode(line[3:])
                    if name.endswith("/"):
                        raise ValueError("Untracked directory")
                    path = root / name
                    key.append(hashlib.sha256(line).digest())
                    if path.exists() or path.is_symlink():
                        paths.add(path)
    for name in config:
        path = root / name
        if path.exists() or path.is_symlink():
            paths.add(path)
    return key, paths


def _stable(files):
    try:
        for path, dev, ino, ctime, _ in files:
            current = path.lstat()
            if (current.st_dev, current.st_ino, current.st_ctime_ns) != (
                dev,
                ino,
                ctime,
            ):
                return False
    except OSError:
        return False
    return True


def _fingerprint(cwd, workspace, command, env, cpus, inputs, offline, timeout):
    """Return no key if any claimed input is missing, unbounded, or moves while read."""
    root, common = workspace
    try:
        if not inputs or len(inputs) > 512:
            return None
        head = _git(cwd, env, "--verify", "HEAD") if common else None
        ref = _git(cwd, env, "--symbolic-full-name", "HEAD") if common else None
        exe = _executable(cwd, command[0], env)
        if not exe or (common and (not head or not ref)):
            return None
        tools = tuple(_executable(cwd, name, env) for name in TOOLCHAINS)
        files = []
        size = 0
        index, dependencies = _dependencies(root, common, env)
        paths = {cwd / item for item in inputs} | dependencies
        if len(paths) > 512:
            return None
        if any(
            not path.is_relative_to(root) or path.resolve(strict=True) != path
            for path in paths
        ):
            return None
        for path in sorted(paths | {exe[1]}):
            before = path.stat()
            size += before.st_size
            if not stat.S_ISREG(before.st_mode) or size > MAX_INPUT_BYTES:
                return None
            # Reject a swap to a FIFO, symlink or another inode between
            # stat and open. Recheck earlier inputs after the last read.
            with os.fdopen(
                os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb"
            ) as stream:
                if not os.path.samestat(before, os.fstat(stream.fileno())):
                    return None
                digest = hashlib.file_digest(stream, "sha256").digest()
            after = path.stat()
            if (
                not os.path.samestat(before, after)
                or before.st_ctime_ns != after.st_ctime_ns
            ):
                return None
            files.append((path, after.st_dev, after.st_ino, after.st_ctime_ns, digest))
        # A checkout at the same commit, a new staged or untracked file,
        # or a new config can leave all previously observed inodes unchanged.
        # Sample these again after the potentially long file reads.
        if _dependencies(root, common, env) != (index, dependencies):
            return None
        if common and (
            _workspace(cwd, env) != workspace
            or _git(cwd, env, "--verify", "HEAD") != head
            or _git(cwd, env, "--symbolic-full-name", "HEAD") != ref
        ):
            return None
        if not _stable(files):
            return None
        return _digest(
            (
                cwd,
                workspace,
                head,
                ref,
                index,
                command,
                sorted(env.items()),
                cpus,
                exe,
                tools,
                files,
                offline,
                float(timeout),
            )
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _recent(path):
    now = time.time()
    try:
        with os.fdopen(
            os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb"
        ) as stream:
            st = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.getuid()
                or st.st_mode & 0o022
                or st.st_nlink != 1
                or st.st_size > 65536
            ):
                return {}
            raw = json.loads(stream.read(65537))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        k: v
        for k, v in raw.items()
        if re.fullmatch("[a-f0-9]{64}", k)
        and isinstance(v, list)
        and len(v) == 3
        and isinstance(v[0], str)
        and re.fullmatch("[a-f0-9]{64}", v[0])
        and type(v[1]) in (int, float)
        and 0 < v[1] <= now
        and 0 <= now - v[1] < TTL
        and type(v[2]) in (int, float)
        and 0 <= v[2] < 86400
    }


def _execute(cwd, argv, env, fds=(), *, timeout=runtime6.DEFAULT_TIMEOUT, cancel=None):
    stats, tail = runtime6.execute(cwd, argv, env, fds, timeout, cancel)
    if stats["exit_code"]:
        for line in tail.decode(errors="replace").splitlines()[-24:]:
            if PRIVATE.search(line) or re.search(
                r"(?i)bearer|://\S+@|sk-[a-z0-9_-]{10,}", line
            ):
                line = "[sensitive diagnostic omitted]"
            print("".join(c for c in line if c.isprintable()), file=sys.stderr)
    return stats


def _bee(root, command, scope, mandatory, timeout, cancel):
    name = Path(command[0]).name
    if name == "bf-check":
        if len(command) < 2 or command[1] in (
            "prepare",
            "snapshot",
            "deps",
            "queue",
            "status",
            "--external",
        ):
            raise ValueError("Specify a Bee Flow test action.")
        args = command[1:]
    else:
        if name == "bf-queue":
            if (
                len(command) < 4
                or command[2] != "--"
                or scope not in ("all", command[1])
            ):
                raise ValueError("Expected bf-queue <scope> -- <command>.")
            scope, command = command[1], command[3:]
        _validate(command)
        if not re.fullmatch("[a-z][a-z0-9-]*", scope) or Path(command[0]).name in (
            "bf-queue",
            "bf-check",
        ):
            raise ValueError("Use one Bee Flow scheduler and a valid scope.")
        name, args = "bf-queue", [scope, "--", *command]
    env = _environment(root)
    # bf-check fingerprints the entire relevant dependency tree for these focused checks.
    managed = (
        not mandatory
        and name == "bf-check"
        and len(args) == 2
        and args[0] in ("server", "ui")
        and any(s in args[1] for s in (".test.", ".spec."))
        and env.get("BF_CHECK_FRESH") != "1"
    )
    if not managed:
        env["BF_CHECK_FRESH"] = "1"
    print(f"Running through {name}.", file=sys.stderr, flush=True)
    scheduler5.disk(root)
    stats = _execute(
        root,
        [discovery.HOME / ".local/bin" / name, *args],
        env,
        timeout=timeout,
        cancel=cancel,
    )
    return dict(
        stats,
        scheduler=name,
        cpus=None,
        cache="scheduler-managed" if managed else "disabled",
        scheduler_reused=None if managed else False,
    )


def _record(path, identity, value=None, lookup=False, cancel=None):
    # All projects share one bounded success ledger. Never hold this lock while running commands.
    with scheduler5.lock(
        path.with_suffix(".lock"), time.monotonic() + 3, cancel=cancel
    ):
        records = _recent(path)
        previous = records.pop(identity, None)
        if lookup:
            return previous
        if value:
            records[identity] = value
        if previous or value:
            discovery.save(path, dict(list(records.items())[-MAX_RECORDS:]))
    return None


def _local(
    cwd, workspace, command, env, inputs, reusable, offline, final, timeout, cancel
):
    identity = _digest((cwd, command))
    with scheduler5.lease(
        workspace[0],
        identity,
        interactive=final,
        want=2,
        lookup=reusable,
        cancel=cancel,
    ) as ticket:
        # Inspect the ledger first. The workspace lease serializes cooperating
        # writers, but a checkout or editor can change any input during the
        # ledger wait. Validate the entire candidate after releasing that lock.
        cache = discovery.STATE / "checks.json"
        previous = _record(cache, identity, lookup=reusable, cancel=cancel)
        if _workspace(cwd, env) != workspace:
            raise ValueError(
                "Workspace changed while waiting for the local check slot."
            )
        cpus = ticket["cpus"]
        admission = {
            "queue_seconds": ticket["wait_s"],
            "duplicate": ticket["duplicate"],
        }
        snapshot = (cwd, workspace, command, env, cpus, inputs, offline, timeout)
        before = _fingerprint(*snapshot) if reusable else None
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Cancelled during cache lookup")
        if (
            before
            and previous
            and previous[0] == before
            and 0 <= time.time() - previous[1] < TTL
        ):
            return {
                **admission,
                "exit_code": 0,
                "cpu_seconds": None,
                "max_rss_kib": None,
                "cpus": None,
                "scheduler": "local",
                "cache": "hit",
                "previous_elapsed": previous[2],
            }
        if previous:
            _record(cache, identity, cancel=cancel)
        # Pure lookups run no command. A miss still needs fresh admission for disk writes.
        if reusable and scheduler5.disk(cwd) == "watch" and not ticket["watch"]:
            raise ValueError("Disk pressure changed during cache lookup")
        # A forced execution or failure invalidates an older success before starting.
        print(
            f"Running local check on {len(cpus)} CPU(s).", file=sys.stderr, flush=True
        )
        argv = [
            "/usr/bin/nice",
            "-n",
            str(max(0, 10 - os.nice(0))),
            "/usr/bin/taskset",
            "-c",
            ",".join(map(str, cpus)),
        ]
        if offline:
            argv += [
                "/usr/bin/bwrap",
                "--unshare-net",
                "--die-with-parent",
                "--bind",
                "/",
                "/",
                "--dev",
                "/dev",
                "--",
            ]
        started = time.monotonic()
        stats = _execute(
            cwd, [*argv, *command], env, ticket["fds"], timeout=timeout, cancel=cancel
        )
        duration = round(time.monotonic() - started, 6)
        state = "disabled"
        if reusable:
            if stats["exit_code"] != 0:
                state = "failed"
            elif (
                before
                and _workspace(cwd, env) == workspace
                and before == _fingerprint(*snapshot)
            ):
                _record(cache, identity, value=[before, time.time(), duration])
                state = "recorded"
            else:
                state = "unstable"
        return dict(stats, **admission, scheduler="local", cpus=len(cpus), cache=state)


def _validate(command):
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(s, str) and "\0" not in s for s in command)
        or not command[0]
        or command[0].startswith("-")
        or Path(command[0]).name
        in (
            "sh",
            "bash",
            "zsh",
            "dash",
            "fish",
            "eval",
            "env",
            "t3-router",
            "t3-visual",
            "t3",
            "codex",
        )
    ):
        raise ValueError("Provide a direct, approved local check command.")

    if Path(command[0]).name == "t3-check":
        raise ValueError(
            "Run t3-check directly. Its verification already uses the queue."
        )


def run(
    cwd: Path,
    command: list[str],
    *,
    inputs=(),
    reuse=False,
    final=False,
    scope="all",
    job=None,
    offline=False,
    timeout=runtime6.DEFAULT_TIMEOUT,
    cancel=None,
) -> dict:
    """Run one foreground check. The CLI owns any job attribution and evidence policy."""
    _validate(command)
    runtime6.validate(timeout)
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Cancelled before admission")
    start = time.monotonic()
    cwd = cwd.resolve(strict=True)
    env = _environment(cwd, offline)
    root, common = _workspace(cwd, env)
    name = Path(command[0]).name
    mandatory = final or any(GATE.search(Path(a).name) for a in command)
    if common == (discovery.HOME / "Projects/Bee-Flow/.git").resolve():
        if offline:
            raise ValueError("Bee Flow uses the existing scheduler. Omit --offline.")
        result = _bee(root, command, scope, mandatory, timeout, cancel)
    else:
        if name in ("bf-check", "bf-queue"):
            raise ValueError("Bee Flow checks require a verified Bee Flow worktree.")
        result = _local(
            cwd,
            (root, common),
            command,
            env,
            tuple(inputs),
            reuse and not mandatory,
            offline,
            mandatory,
            timeout,
            cancel,
        )
    result.setdefault("previous_elapsed", None)
    result.update(
        reused=result["cache"] == "hit", elapsed=round(time.monotonic() - start, 6)
    )
    message = (
        "Reused recent development result."
        if result["reused"]
        else f"Check exited {result['exit_code']}."
    )
    print(message, file=sys.stderr, flush=True)
    return result
