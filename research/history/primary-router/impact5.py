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

VERSION = "impact-6.0:" + sys.version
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
CONFIG = {"go.mod", "tsconfig.json", "jsconfig.json"}
TEST = re.compile(
    r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.(?:go|py|sql|pgsql|psql)|"
    r"[^/]+\.(?:test|spec)\.(?:[cm]?[jt]s|[jt]sx|sql|pgsql|psql)|"
    r"test\.(?:[cm]?[jt]s|[jt]sx|py)|test_[^/]+\.(?:sql|pgsql|psql))$"
    r"|(?:^|/)(?:tests?|__tests__)/.*\.(?:sql|pgsql|psql)$"
)
RISK = re.compile(
    r"(?:schema|migrat|security|auth|payment|session|permission|shared|contracts?|__init__|conftest|\.config\.|\.d\.ts$)",
    re.IGNORECASE,
)
IMPORT = re.compile(
    r"""\b(?:from|import|require(?:\.resolve)?)\s*(?:\(\s*)?["'\x60]([^"'\x60\n]{1,256})["'\x60]"""
)
IDENT = r'(?:"[^"\n]{1,128}"|\[[^\]\n]{1,128}\]|\x60[^\x60\n]{1,128}\x60|[\w$]+)'
TABLE = re.compile(
    rf"(?i)\b(?:table|from|join|into|update|references|view|on|truncate)\s+"
    rf"(?:(?:if\s+(?:not\s+)?exists|only)\s+)?(?:{IDENT}\s*\.\s*)?({IDENT})"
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
                    isinstance(dep, str)
                    and HEX.fullmatch(dep[1:] if dep.startswith(("?", "#")) else dep)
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
                if path.suffix not in SOURCES and name not in CONFIG:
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


def _ancestors(folder):
    if posixpath.isabs(folder) or len(folder) > 512:
        raise ValueError
    while folder:
        yield folder
        folder = posixpath.dirname(folder)
    yield ""


def _web_config(name, data, reasons):
    """Only interpret bounded literal path mappings. Never load config extensions."""
    try:
        config = json.loads(data)
        if "extends" in config or "references" in config:
            reasons.add("package")
        options = config.get("compilerOptions", {})
        paths = options.get("paths", {})
        base = options.get("baseUrl", ".")
        if (
            not isinstance(paths, dict)
            or len(paths) > 64
            or not isinstance(base, str)
            or len(base) > 256
        ):
            raise ValueError
        folder = posixpath.normpath(posixpath.join(posixpath.dirname(name), base))
        rules = []
        for pattern, values in paths.items():
            if (
                pattern.count("*") > 1
                or len(pattern) > 256
                or not isinstance(values, list)
                or not 1 <= len(values) <= 8
            ):
                raise ValueError
            for value in values:
                if (
                    not isinstance(value, str)
                    or len(value) > 256
                    or value.count("*") > 1
                ):
                    raise ValueError
                rules.append((pattern.partition("*"), posixpath.join(folder, value)))
        if "baseUrl" in options:
            rules.append((("", "*", ""), posixpath.join(folder, "*")))
        return rules
    except (ValueError, TypeError, RecursionError, AttributeError):
        reasons.add("parse")
        return []


def _parse(name, source, module, rules=()):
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
        # SQL relations can connect multiple scripts. Script includes are directional.
        marker = (
            "?" if value.startswith("opt:") else "#" if value.startswith("sql:") else ""
        )
        deps.add(marker + _key(value))

    def python_import(path):
        kind = "opt:" if path.split("/")[0] in sys.stdlib_module_names else "py:"
        add(kind + path)
        for parent in _ancestors(posixpath.dirname(path)):
            if parent:
                add("opt:init:" + parent)

    def web_target(value):
        target = posixpath.normpath(re.split(r"[?#]", value, maxsplit=1)[0])
        add("file:" + target)
        if target.endswith((".js", ".jsx", ".mjs", ".cjs")):
            add("file:" + posixpath.splitext(target)[0])

    try:
        text = source.decode("utf-8-sig")
        if posixpath.basename(name) in CONFIG:
            return [[], []]
        for token in SQL_FILE.findall(text):
            add("file:" + local(token))
            add("file:" + token)
        if ext == ".py":
            if TEST.search(name):
                for parent in _ancestors(folder):
                    add("opt:fixture:" + parent)
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        python_import(alias.name.replace(".", "/"))
                elif isinstance(node, ast.ImportFrom):
                    prefix = (node.module or "").replace(".", "/")
                    if node.level:
                        prefix = local("../" * (node.level - 1) + prefix)
                    if node.module:
                        python_import(prefix)
                    elif node.level:
                        add("opt:init:" + prefix)
                    for alias in node.names:
                        kind = "opt:" if node.module else "py:"
                        add(kind + posixpath.normpath(prefix + "/" + alias.name))
                elif isinstance(node, ast.Call) and getattr(
                    node.func, "id", getattr(node.func, "attr", "")
                ) in {"import_module", "__import__", "exec", "eval"}:
                    flags.add("dynamic")
                    if (
                        getattr(node.func, "id", getattr(node.func, "attr", ""))
                        in {"import_module", "__import__"}
                        and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)
                    ):
                        value = node.args[0].value
                        level = len(value) - len(value.lstrip("."))
                        path = value[level:].replace(".", "/")
                        python_import(
                            local("../" * (level - 1) + path) if level else path
                        )
        elif ext in WEB or ext == ".css":
            if ext == ".css":
                flags.add("styles")
            if re.search(
                r"\b(?:import|require(?:\.resolve)?)\s*\(|\bimport\.meta\.glob", text
            ):
                flags.add("dynamic")
            for i, value in enumerate(IMPORT.findall(text)):
                if i >= 256:
                    raise ValueError
                if not value.startswith(".") and ext != ".css":
                    flags.add("external")
                    for (left, star, right), destination in rules:
                        if not star and value == left:
                            web_target(destination)
                        elif (
                            star
                            and value.startswith(left)
                            and value.endswith(right)
                            and len(value) >= len(left) + len(right)
                        ):
                            web_target(
                                destination.replace(
                                    "*", value[len(left) : len(value) - len(right)]
                                )
                            )
                else:
                    web_target(local(value))
            if ext == ".css":
                for value in re.findall(
                    r"""(?i)@import\s*url\(\s*["']?([^)"'\s]+)""", text
                ):
                    web_target(local(value))
        elif ext == ".go":
            add("go:" + folder)
            if name.endswith("_test.go"):
                add("go-tests:" + folder)
            if not module or "//go:" in text:
                flags.add("package")
            for match in re.finditer(
                r"(?m)^[ \t]*import[ \t]*(?:\(([^)]*)\)|([^\n]+))", text
            ):
                for value in re.findall(r'["`]([^"`\n]+)["`]', match[1] or match[2]):
                    kind = (
                        "go-import:"
                        if module
                        and (value == module or value.startswith(module + "/"))
                        else "opt:go-import:"
                    )
                    add(kind + value)
            for line in re.findall(r"(?m)^[ \t]*//go:embed[ \t]+(.+)$", text):
                for token in line.split():
                    add("file:" + local(token.strip('"\x60')))
        if ext in SQL or re.search(
            r"(?i)\b(?:select|insert|delete|update|create|alter)\b", text
        ):
            if ext in SQL:
                flags.add("database")
                for token in re.findall(
                    r"(?im)^[ \t]*(?:\\ir?|\.read)[ \t]+([\w./-]{1,256})", text
                ):
                    add("file:" + local(token))
                    add("file:" + token)
            for value in TABLE.findall(text):
                add("sql:" + value.strip('"[]\x60').lower())
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return [[], ["parse"]]
    return [sorted(deps), sorted(flags)]


def _graph(files, old, fresh, root, result, reasons, deadline):
    modules = {}
    module_inputs = {}
    configs = {}
    # Resolve nearest config by directory. Cache only digests, including the
    # config path because relative aliases move with the config.
    for name, data in files.items():
        base = posixpath.basename(name)
        if base not in CONFIG:
            continue
        if time.monotonic() >= deadline:
            raise TimeoutError
        folder = posixpath.dirname(name)
        if base == "go.mod":
            match = re.search(rb'(?m)^[ \t]*module\s+"?([^"\s]{1,512})', data)
            modules[folder] = match[1].decode() if match else ""
            module_inputs[name] = hashlib.sha256(data).hexdigest()
            if folder or not match or re.search(rb"(?m)^[ \t]*replace\b", data):
                reasons.add("package")
        else:
            identity = _key(name + "\0" + hashlib.sha256(data).hexdigest())
            configs[name] = (identity, _web_config(name, data, reasons))
    prefix = (
        VERSION
        + "\0"
        + str(root)
        + "\0"
        + _key(json.dumps(module_inputs, sort_keys=True))
        + "\0"
    )
    aliases = defaultdict(set)
    refs = defaultdict(set)

    def alias(value):
        aliases[_key(value)].add(name)

    for name, data in files.items():
        if time.monotonic() >= deadline or len(refs) > 25000:
            raise TimeoutError
        stem, ext = posixpath.splitext(name)
        folder = posixpath.dirname(name)
        module_root = ""
        config_id, rules = "", []
        if ext == ".go":
            module_root = next((p for p in _ancestors(folder) if p in modules), "")
        elif ext in WEB and configs:
            for parent in _ancestors(folder):
                config = configs.get(
                    posixpath.join(parent, "tsconfig.json")
                ) or configs.get(posixpath.join(parent, "jsconfig.json"))
                if config:
                    config_id, rules = config
                    break
        module = modules.get(module_root, "")
        key = _key(
            prefix + name + "\0" + config_id + "\0" + hashlib.sha256(data).hexdigest()
        )
        if key in old:
            result["hits"] += 1
            row = old[key]
        else:
            result["parsed"] += 1
            row = _parse(name, data, module, rules)
        fresh[key] = row
        dependencies, flags = row
        reasons.update(set(flags) - {"database", "styles"})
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
                if stem.endswith("/__init__"):
                    alias("opt:init:" + value)
            if posixpath.basename(stem) == "conftest":
                alias("opt:fixture:" + folder)
        if ext == ".go":
            # Test helpers affect sibling tests, but are not part of imports.
            alias(("go-tests:" if name.endswith("_test.go") else "go:") + folder)
            if module and not name.endswith("_test.go"):
                package = (
                    module + folder[len(module_root) :]
                    if module_root
                    else posixpath.join(module, folder).rstrip("/")
                )
                alias("go-import:" + package)
                alias("opt:go-import:" + package)
        for dep in dependencies:
            refs[dep].add(name)
            if ext in SQL and dep.startswith("#"):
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
                if (
                    len(providers) > 1
                    and not dep.startswith("#")
                    and any(not name.endswith(".go") for name in providers)
                ):
                    reasons.add("ambiguous")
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
            }
            targets = set()
            for changed in paths:
                if changed not in files or posixpath.basename(changed) in CONFIG:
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
            if time.monotonic() > deadline:
                raise TimeoutError
            if len(targets) > 64:
                reasons.add("many")
                # The gate runs Go checks by package. Give each directory a
                # first representative before filling the cap with siblings.
                direct = targets.intersection(paths)
                folders = {posixpath.dirname(t) for t in direct}
                first, rest = [], []
                for name in sorted(targets - direct):
                    folder = posixpath.dirname(name)
                    (rest if folder in folders else first).append(name)
                    folders.add(folder)
                targets = direct | set((first + rest)[: max(0, 64 - len(direct))])
            result["targets"] = sorted(targets)[:64]
    except TimeoutError:
        reasons.add("budget")
    except (OSError, ValueError, TypeError, RecursionError, MemoryError, RuntimeError):
        result["targets"] = []
        reasons.add("unavailable")
    result.update(reasons=sorted(reasons), broaden=bool(reasons))
    return result
