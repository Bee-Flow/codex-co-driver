"""Bounded advisory reverse-dependency analysis. Never runs code or verifies changes."""

import ast
import fcntl
import hashlib
import json
import os
import posixpath
import re
import stat
import sys
import tempfile
import time
from collections import defaultdict, deque
from contextlib import contextmanager, suppress
from pathlib import Path

import discovery

VERSION = "impact-5.2:" + sys.version
MAX_SOURCE = 256 * 1024
MAX_BYTES = 16 * 1024**2
MAX_INDEX = 4 * 1024**2
MAX_FILES = 3000
MAX_ENTRIES = 9000
SKIP = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "vendor",
    ".next",
    "coverage",
    "target",
}
WEB = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"}
SQL = {".sql", ".pgsql", ".psql"}
SOURCES = WEB | SQL | {".py", ".go", ".css"}
TEST = re.compile(
    r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.(?:go|py|sql)|[^/]+\.(?:test|spec)\.\w+)$|(?:^|/)(?:tests?|__tests__)/.*\.(?:sql|pgsql|psql)$"
)
RISK = re.compile(
    r"(?:schema|migrat|security|auth|payment|session|permission|shared|contracts?|__init__|conftest|\.config\.|\.d\.ts$)",
    re.IGNORECASE,
)
IMPORT = re.compile(
    r"""\b(?:from|import|require)\s*(?:\(\s*)?["']([^"'\n]{1,256})["']"""
)
TABLE = re.compile(
    r"""(?i)\b(?:table|from|join|into|update|references|view|on)\s+(?:(?:if\s+(?:not\s+)?exists|only)\s+)?((?:[\w".`]+))"""
)
SQL_FILE = re.compile(
    r"""["'`]([\w./-]{1,256}\.(?:sql|pgsql|psql))["'`]""", re.IGNORECASE
)
FLAGS = {"dynamic", "parse", "package", "external", "styles", "database"}
SAFE = re.compile(r"[a-zA-Z0-9_@.][\w@.+-]*(?:/[a-zA-Z0-9_@.][\w@.+-]*)*")
HEX = re.compile(r"[a-f0-9]{64}")


def _key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _relative(value):
    return (
        isinstance(value, str)
        and len(value) <= 512
        and SAFE.fullmatch(value)
        and not {"..", "."}.intersection(value.split("/"))
    )


def _index(file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size > MAX_INDEX:
        return {}
    try:
        with os.fdopen(
            os.open(file, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK), "rb"
        ) as stream:
            checksum, body = stream.read(MAX_INDEX + 1).split(b"\n", 1)
        if checksum != hashlib.sha256(body).hexdigest().encode():
            return {}
        index = json.loads(body)
        if not isinstance(index, dict) or len(index) > MAX_FILES:
            return {}
        for key, (dependencies, flags) in index.items():
            if not (
                HEX.fullmatch(key)
                and isinstance(dependencies, list)
                and len(dependencies) <= 256
                and isinstance(flags, list)
                and set(flags) <= FLAGS
                and all(
                    isinstance(dep, str) and HEX.fullmatch(dep.removeprefix("?"))
                    for dep in dependencies
                )
            ):
                return {}
        return index
    except (ValueError, TypeError, RecursionError, OSError):
        return {}


@contextmanager
def _cache(root):
    # Sixteen bounded slots. Cache values contain digests and closed flags only.
    # A busy index never blocks an interactive turn indefinitely.
    folder = discovery.STATE / "impact5"
    if folder.resolve() != folder or folder.is_relative_to(root):
        raise ValueError
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    s = folder.stat()
    if s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError
    slot = _key(str(root))[0]
    file = folder / (slot + ".idx")
    deadline = time.monotonic() + 0.35
    with os.fdopen(
        os.open(
            folder / (slot + ".lock"), os.O_NOFOLLOW | os.O_CREAT | os.O_RDWR, 0o600
        ),
        "r+",
    ) as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError
                time.sleep(0.01)
        old = _index(file)
        fresh = {}
        yield old, fresh
        if old != fresh and fresh:
            payload = json.dumps(fresh, separators=(",", ":")).encode()
            payload = hashlib.sha256(payload).hexdigest().encode() + b"\n" + payload
            if len(payload) <= MAX_INDEX:
                with (
                    suppress(OSError),
                    tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp,
                ):
                    try:
                        tmp.write(payload)
                        tmp.flush()
                        os.replace(tmp.name, file)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)


def _stamp(s):
    return (s.st_dev, s.st_ino, s.st_ctime_ns, s.st_mtime_ns, s.st_size)


def _scan(root, reasons, deadline):
    entries = size = 0
    files = {}
    stamps = {}

    def visit(directory, fd, depth):
        nonlocal entries, size
        stamps[directory] = _stamp(os.fstat(fd))
        with os.scandir(fd) as children:
            for entry in children:
                entries += 1
                if entries > MAX_ENTRIES or depth > 40 or time.monotonic() >= deadline:
                    raise TimeoutError
                name = entry.name
                if name.startswith(".") or name in SKIP:
                    continue
                path = directory / name
                if entry.is_symlink():
                    reasons.add("symlink")
                    continue
                if entry.is_dir(follow_symlinks=False):
                    child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    try:
                        visit(path, child, depth + 1)
                    finally:
                        os.close(child)
                    continue
                if path.suffix not in SOURCES and name != "go.mod":
                    continue
                rel = path.relative_to(root).as_posix()
                s = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(s.st_mode) or not _relative(rel) or s.st_nlink != 1:
                    reasons.add("unsafe_path")
                    continue
                size += s.st_size
                if (
                    size > MAX_BYTES
                    or len(files) >= MAX_FILES
                    or time.monotonic() >= deadline
                ):
                    raise TimeoutError
                if s.st_size > MAX_SOURCE:
                    reasons.add("oversize")
                    continue
                stamps[path] = _stamp(s)
                with os.fdopen(
                    os.open(
                        name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd
                    ),
                    "rb",
                ) as stream:
                    if _stamp(os.fstat(stream.fileno())) != _stamp(s):
                        raise ValueError
                    source = stream.read(MAX_SOURCE + 1)
                    if len(source) != s.st_size or _stamp(
                        os.fstat(stream.fileno())
                    ) != _stamp(s):
                        raise ValueError
                    files[rel] = source

    fd = os.open(root, os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        visit(root, fd, 0)
    finally:
        os.close(fd)
    return files, stamps


def _parse(name, source, module):
    """Digest logical import names. Resolve to current files on every request."""
    deps = set()
    flags = set()
    folder = posixpath.dirname(name)
    ext = posixpath.splitext(name)[1]

    def local(value):
        return posixpath.normpath(posixpath.join(folder, value))

    def add(value):
        if len(deps) >= 256:
            raise ValueError
        deps.add(("?" if value.startswith("opt:") else "") + _key(value))

    try:
        text = source.decode("utf-8-sig")
        for token in SQL_FILE.findall(text):
            add("file:" + local(token))
            add("file:" + token)
        if ext == ".py":
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        kind = (
                            "opt:"
                            if alias.name.split(".")[0] in sys.stdlib_module_names
                            else "py:"
                        )
                        add(kind + alias.name.replace(".", "/"))
                elif isinstance(node, ast.ImportFrom):
                    prefix = (node.module or "").replace(".", "/")
                    if node.level:
                        prefix = local("../" * (node.level - 1) + prefix)
                    if node.module:
                        kind = (
                            "opt:"
                            if prefix.split("/")[0] in sys.stdlib_module_names
                            else "py:"
                        )
                        add(kind + prefix)
                    for alias in node.names:
                        kind = "opt:" if node.module else "py:"
                        add(kind + posixpath.normpath(prefix + "/" + alias.name))
                elif isinstance(node, ast.Call) and getattr(
                    node.func, "id", getattr(node.func, "attr", "")
                ) in {"import_module", "__import__", "exec", "eval"}:
                    flags.add("dynamic")
        elif ext in WEB or ext == ".css":
            if ext == ".css":
                flags.add("styles")
            if re.search(r"\b(?:import|require)\s*\(|\bimport\.meta\.glob", text):
                flags.add("dynamic")
            for value in IMPORT.findall(text):
                if not value.startswith(".") and ext != ".css":
                    flags.add("external")
                else:
                    target = local(value.split("?")[0])
                    add("file:" + target)
                    if target.endswith((".js", ".mjs", ".cjs")):
                        add("file:" + posixpath.splitext(target)[0])
            if ext == ".css":
                for value in re.findall(
                    r"""@import\s+url\(\s*["']?([^)"'\s]+)""", text
                ):
                    add("file:" + local(value))
        elif ext == ".go":
            add("go:" + folder)
            if not module or "//go:" in text:
                flags.add("package")
            for match in re.finditer(
                r"(?m)^[ \t]*import[ \t]*(?:\(([^)]*)\)|([^\n]+))", text
            ):
                for value in re.findall(r'["`]([^"`\n]+)["`]', match[1] or match[2]):
                    if module and (value == module or value.startswith(module + "/")):
                        add("go:" + value[len(module) :].lstrip("/"))
        if ext in SQL or re.search(
            r"(?i)\b(?:select|insert|delete|update|create|alter)\b", text
        ):
            if ext in SQL:
                flags.add("database")
            for value in TABLE.findall(text):
                add("sql:" + value.rsplit(".", 1)[-1].strip('"`').lower())
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return [[], ["parse"]]
    return [sorted(deps), sorted(flags)]


def _graph(files, old, fresh, root, result, reasons, deadline):
    module = re.search(rb"(?m)^module\s+([^\s]+)", files.get("go.mod", b""))
    module = module[1].decode() if module else ""
    if any(n.endswith("/go.mod") for n in files):
        reasons.add("package")
    prefix = VERSION + "\0" + str(root) + "\0" + module + "\0"
    aliases = defaultdict(set)
    refs = defaultdict(set)

    def alias(value):
        aliases[_key(value)].add(name)

    for name, data in files.items():
        if time.monotonic() >= deadline or len(refs) > 25000:
            raise TimeoutError
        key = _key(prefix + name + "\0" + hashlib.sha256(data).hexdigest())
        if key in old:
            result["hits"] += 1
            row = old[key]
        else:
            result["parsed"] += 1
            row = _parse(name, data, module)
        fresh[key] = row
        dependencies, flags = row
        reasons.update(set(flags) - {"database", "styles"})
        stem, ext = posixpath.splitext(name)
        alias("file:" + name)
        if ext in WEB:
            alias("file:" + stem)
            if stem.endswith("/index"):
                alias("file:" + posixpath.dirname(stem))
        if ext == ".py":
            path = stem.removesuffix("/__init__")
            for value in {path, path.removeprefix("src/")}:
                alias("py:" + value)
                alias("opt:" + value)
        if ext == ".go":
            alias("go:" + posixpath.dirname(name))
        for dep in dependencies:
            refs[dep].add(name)
            if ext in SQL:
                aliases[dep].add(name)
    return refs, aliases


def analyze(root: Path, paths: list[str]):
    """Return bounded test hints only. Callers must still enforce all mandatory checks."""
    result = {"targets": [], "broaden": True, "reasons": [], "hits": 0, "parsed": 0}
    reasons = set()
    try:
        root = Path(root).absolute()
        if (
            root.resolve() != root
            or root in (Path.home(), Path("/"))
            or root.is_relative_to(discovery.STATE)
            or not isinstance(paths, (list, tuple))
            or not paths
            or len(paths) > 128
            or not all(_relative(p) for p in paths)
        ):
            raise ValueError
        deadline = time.monotonic() + 1.5
        with _cache(root) as (old, fresh):
            files, stamps = _scan(root, reasons, deadline)
            refs, aliases = _graph(files, old, fresh, root, result, reasons, deadline)
            reverse = defaultdict(set)
            edges = 0
            for dep, readers in refs.items():
                providers = aliases.get(dep.removeprefix("?"))
                if not providers:
                    if not dep.startswith("?"):
                        reasons.add("unresolved")
                    continue
                edges += len(providers) * len(readers)
                if edges > 50000 or time.monotonic() > deadline:
                    raise TimeoutError
                for provider in providers:
                    reverse[provider].update(readers)
            tests = {
                name
                for name in files
                if TEST.search(name)
                or (
                    "__tests__" in name.split("/")
                    and posixpath.splitext(name)[1] in WEB
                )
                or posixpath.basename(name) == "test.py"
            }
            targets = set()
            for changed in paths:
                if changed not in files or changed.endswith("go.mod"):
                    reasons.add("unmapped")
                    continue
                if RISK.search(changed):
                    reasons.add("risk")
                if changed.endswith(".css"):
                    reasons.add("styles")
                if posixpath.splitext(changed)[1] in SQL:
                    reasons.add("database")
                seen = {changed}
                todo = deque([changed])
                while todo:
                    node = todo.popleft()
                    for nxt in reverse[node]:
                        if nxt not in seen:
                            seen.add(nxt)
                            todo.append(nxt)
                found = seen & tests
                if not found:
                    reasons.add("uncovered")
                targets.update(found)
                if time.monotonic() > deadline:
                    raise TimeoutError
            if any(_stamp(path.lstat()) != stamp for path, stamp in stamps.items()):
                raise ValueError
            if len(targets) > 64:
                reasons.add("many")
            result["targets"] = sorted(targets)[:64]
    except TimeoutError:
        reasons.add("budget")
    except (OSError, ValueError, TypeError, RecursionError, MemoryError, RuntimeError):
        result["targets"] = []
        reasons.add("unavailable")
    result.update(reasons=sorted(reasons), broaden=bool(reasons))
    return result
