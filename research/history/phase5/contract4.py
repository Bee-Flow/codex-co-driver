"""Small flat Python projects. Independently re-run existing assertion scripts in isolation."""

import ast
import json
import os
import re
import subprocess
from pathlib import Path


def scripts(root, paths, baseline):
    if not paths or any(not re.fullmatch(r"[A-Za-z_]\w*\.py", p) for p in paths):
        return []
    files = sorted(root.glob("*.py"))
    if not 2 <= len(files) <= 32 or any(
        not p.is_file()
        or p.is_symlink()
        or p.stat().st_size > 131072
        or not re.fullmatch(r"[A-Za-z_]\w*\.py", p.name)
        for p in files
    ):
        return []
    tracked_files = set(
        subprocess.check_output(
            ["git", "--no-optional-locks", "ls-files", "-z", "--", "*.py"],
            cwd=root,
            timeout=2,
        )
        .decode(errors="surrogateescape")
        .split("\0")
    )
    if not set(paths) <= {p.name for p in files} or any(
        p.name not in tracked_files for p in files
    ):
        return []
    tests = [p for p in files if p.stem.startswith("test_") or p.stem.endswith("_test")]
    if not 1 <= len(tests) <= 4 or any(
        p.name in paths or p.name in baseline for p in tests
    ):
        return []
    if any(
        (root / name).exists()
        for name in (
            "tests",
            "conftest.py",
            "pytest.ini",
            "pyproject.toml",
            "setup.py",
            "tox.ini",
        )
    ):
        return []
    changed = {Path(p).stem for p in paths}
    imports = set()
    for test in tests:
        try:
            tree = ast.parse(test.read_text())
        except (ValueError, SyntaxError, UnicodeError):
            return []
        if any(
            isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            for n in ast.walk(tree)
        ):
            return []
        if not any(isinstance(n, ast.Assert) for n in tree.body):
            return []
        for n in tree.body:
            if isinstance(n, ast.ImportFrom):
                imports.add(n.module)
            if isinstance(n, ast.Import):
                imports.update(x.name for x in n.names)
    if not changed <= imports:
        return []
    return [p.name for p in tests]


def run(root, tests, *, cpu=None):
    # Only bounded Python sources travel over stdin. No project mount, user home,
    # credentials, inherited environment or tool network in the test namespace.
    payload = {}
    for path in root.glob("*.py"):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 131072:
            raise ValueError("invalid source")
        if not re.fullmatch(r"[A-Za-z_]\w*\.py", path.name):
            raise ValueError("invalid module")
        payload[path.name] = path.read_text()
    if len(payload) > 32:
        raise ValueError("oversize project")
    runner = """import json,sys,resource,os
resource.setrlimit(resource.RLIMIT_CPU,(4,4))
resource.setrlimit(resource.RLIMIT_AS,(268435456,268435456))
resource.setrlimit(resource.RLIMIT_FSIZE,(1048576,1048576))
resource.setrlimit(resource.RLIMIT_NPROC,(1,1))
for name,source in json.load(sys.stdin).items():
    with open(name,'x') as out:out.write(source)
sys.path.insert(0,'/work')
name=sys.argv[1]
sys.argv=[name]
with open(name) as f:src=f.read()
exec(compile(src,name,'exec'),{'__file__':name,'__name__':'__main__'})
print('contract-complete',flush=True)
"""
    for test in tests:
        cmd = [
            "/usr/bin/nice",
            "-n",
            "10",
            "/usr/bin/taskset",
            "-c",
            str(cpu if cpu is not None else min(os.sched_getaffinity(0))),
            "/usr/bin/bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--clearenv",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib",
            "/lib64",
            "--dev",
            "/dev",
            "--size",
            "16777216",
            "--tmpfs",
            "/work",
            "--chdir",
            "/work",
            "/usr/bin/python3",
            "-I",
            "-S",
            "-B",
            "-c",
            runner,
            test,
        ]
        import tempfile

        with tempfile.TemporaryFile() as output:
            result = subprocess.run(
                cmd,
                check=False,
                input=json.dumps(payload).encode(),
                stdout=output,
                stderr=subprocess.DEVNULL,
                env={},
                timeout=8,
            )
            output.seek(0)
            if result.returncode or not output.read(1048576).endswith(
                b"contract-complete\n"
            ):
                return False
    return True
