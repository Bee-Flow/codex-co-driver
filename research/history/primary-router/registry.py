"""Narrow tool recommendations from local metadata. No project code is executed."""

import csv
import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from tempfile import NamedTemporaryFile

from intent import FUNCTIONAL, matches

HERE = Path(__file__).resolve().parent
HOME = Path.home()
LOCAL = HOME / ".local"
MODULES = LOCAL / "lib/node_modules"
VERSION_CACHE = HERE / "registry-versions.json"
UNKNOWN = "unknown"
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){0,3}(?:[-+][A-Za-z0-9.\-]+)?")
BEE_PACKAGES = (
    "agent-hub",
    "server",
    "mobile",
    "desktop",
    "e2e",
    "guard-service",
    "classify-service",
    "python-shared",
    "hub-module-sdk",
)


def _catalog():
    with (HERE / "registry.tsv").open(encoding="utf-8") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            row["categories"] = row["categories"].split()
            row["languages"] = row["languages"].split()
            row["terms"] = row["terms"].split("|")
            yield row


CATALOG = tuple(_catalog())


def _text(path, limit=512_000):
    """Ignore non-files and bound reads when inspecting a checkout."""
    try:
        if path.is_file() and path.stat().st_size <= limit:
            with path.open(encoding="utf-8") as source:
                return source.read(limit)
    except (OSError, UnicodeError, ValueError):
        pass
    return ""


def _mapping(path):
    try:
        value = json.loads(_text(path))
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _configured(section, name, default=False):
    try:
        config = tomllib.loads(_text(HOME / ".codex/config.toml"))
        item = config.get(section, {}).get(name)
        return isinstance(item, dict) and item.get("enabled", default) is True
    except (ValueError, AttributeError, RecursionError):
        return False


def _version(value):
    # Never echo URLs or user-controlled configuration values into diagnostics.
    if isinstance(value, str) and len(value) < 70 and VERSION.fullmatch(value):
        return value
    return UNKNOWN


def _executable(path):
    return path.is_file() and os.access(path, os.X_OK)


def _trusted(program):
    """Only allow explicit installation prefixes for optional version probes."""
    path = shutil.which(program)
    if path and Path(path).parent in (LOCAL / "bin", Path("/usr/bin"), Path("/bin")):
        return Path(path)
    return None


def _command(argv):
    env = {
        "PATH": f"{LOCAL}/bin:/usr/bin",
        "GOTOOLCHAIN": "local",
        "GOPROXY": "off",
        "ATLAS_NO_UPDATE_NOTIFIER": "1",
        "LANG": "C",
    }
    try:
        proc = subprocess.run(
            argv,
            check=False,
            cwd=HERE,
            stdin=subprocess.DEVNULL,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=3,
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout[:2048] if proc.returncode == 0 else ""


def _probe(path):
    name = path.name
    if name == "bf-pglite":
        metadata = (
            path.resolve().parent / "node_modules/@electric-sql/pglite/package.json"
        )
        return _version(_mapping(metadata).get("version"))
    if name == "postgres-mcp":
        return _version(
            _mapping(path.resolve().parents[1] / "package.json").get("version")
        )
    if name == "clazy":
        match = re.search(r"\(v([\d.]+)\)", _command([path, "--version"]))
        return _version(match[1]) if match else UNKNOWN
    if name == "go":
        match = re.search(r"go(\d+\.\d+\.\d+)", _command([path, "version"]))
        return _version(match[1]) if match else UNKNOWN
    if name in ("pprof", "benchstat"):
        output = _command(["/usr/bin/go", "version", "-m", path])
        match = re.search(r"\tmod\t\S+\tv([0-9.\-a-f]+)", output)
    else:
        if name == "sqldiff":
            output = _command(["/usr/bin/pacman", "-Qo", path])
        elif name == "sqlite3":
            output = _command([path, "-version"])
        elif name in ("gopls", "isola", "atlas", "sqlc", "tbls"):
            output = _command([path, "version"])
        else:
            output = _command([path, "--version"])
        match = re.search(
            r"(?<![\d.])(\d+\.\d+(?:\.\d+)?(?:[-+][\w.-]+)?|(?<=version )\d+)\b", output
        )
    return _version(match[1]) if match else UNKNOWN


def _stamp(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def _refresh():
    """Version probes are explicit, bounded and never run during prompt routing."""
    records = {}
    programs = {
        r["program"]
        for r in CATALOG
        if r["source"] in ("binary", "expert", "recipe", "python")
    }
    for program in sorted(programs - {"-", "mypy"}):
        path = _trusted(program)
        if path is None:
            continue
        try:
            stamp = _stamp(path)
            version = _probe(path)
        except (OSError, ValueError, RuntimeError):
            continue
        record = {"version": version, "stamp": stamp}
        if program == "/usr/bin/sqlite3":
            record["expert"] = bool(
                _command(
                    [path, "-init", "/dev/null", ":memory:", ".expert", "SELECT 1;"]
                )
            )
        records[program] = record
    with NamedTemporaryFile(
        mode="w", dir=HERE, prefix="registry-versions.", delete=False
    ) as tmp:
        try:
            json.dump(records, tmp, sort_keys=True, indent=2)
            tmp.flush()
            Path(tmp.name).replace(VERSION_CACHE)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return records


def _parents(cwd):
    """Stop at a worktree boundary. Never search sibling projects."""
    for index, path in enumerate([cwd, *cwd.parents]):
        if index > 10 or path == HOME or path == path.parent:
            return
        yield path
        if (path / ".git").exists():
            return


def _python_packages(venv):
    packages = {}
    if venv:
        for folder in venv.glob("lib/python*/site-packages/*.dist-info"):
            name, _, version = folder.name.removesuffix(".dist-info").partition("-")
            packages[name.replace("_", "-").lower()] = _version(version)
    return packages


def _python_declarations(roots):
    for root in roots:
        raw = _text(root / "pyproject.toml")
        try:
            config = tomllib.loads(raw)
        except (ValueError, RecursionError):
            config = {}
        project = config.get("project")
        groups = config.get("dependency-groups")
        dependencies = []
        if isinstance(project, dict):
            dependencies.append(project.get("dependencies"))
            optional = project.get("optional-dependencies")
            if isinstance(optional, dict):
                dependencies.extend(optional.values())
        if isinstance(groups, dict):
            dependencies.extend(groups.values())
        lines = [
            dep
            for group in dependencies
            if isinstance(group, list)
            for dep in group
            if isinstance(dep, str)
        ]
        for file in ("requirements.txt", "requirements-dev.txt"):
            lines.extend(_text(root / file).splitlines())
        if raw or lines:
            result = {}
            for line in lines:
                match = re.match(r"\s*([\w.-]+)(?:\[[^]]+\])?\s*(?:==\s*(\S+))?", line)
                if match:
                    result[match[1].lower().replace("_", "-")] = _version(match[2])
            return result
    return {}


def _project(cwd, text=""):
    roots = list(_parents(Path(cwd).resolve()))
    manifests = {root: _mapping(root / "package.json") for root in roots}
    bee = next(
        (p for p, m in manifests.items() if m.get("name") == "bee-flow-ai-monorepo"),
        None,
    )
    if bee and bee == roots[0] and text:
        packages = [
            p for p in BEE_PACKAGES if _mentions(text, p) and (bee / p).is_dir()
        ]
        if len(packages) == 1:
            return _project(bee / packages[0])
    node = next((p for p in roots if manifests[p]), None)
    manifest = manifests.get(node, {})
    deps = {}
    for group in (
        "dependencies",
        "devDependencies",
        "peerDependencies",
        "optionalDependencies",
    ):
        if isinstance(manifest.get(group), dict):
            deps.update(manifest[group])
    venv = next((p / ".venv" for p in roots if (p / ".venv").is_dir()), None)
    return {
        "roots": roots,
        "manifest": manifest,
        "deps": deps,
        "manager": _manager(manifest, roots),
        "bee_root": bee is not None and bee == roots[0],
        "bee": bee,
        "venv": venv,
        "python": _python_packages(venv),
        "requires": _python_declarations(roots),
        "just": any(
            (p / name).is_file()
            for p in roots
            for name in ("justfile", "Justfile", ".justfile")
        ),
    }


def _manager(manifest, roots):
    manager = str(manifest.get("packageManager", "")).split("@")[0]
    if manager in ("pnpm", "yarn", "npm", "bun"):
        return manager
    for root in roots:
        for marker, candidate in (
            ("pnpm-lock.yaml", "pnpm"),
            ("yarn.lock", "yarn"),
            ("bun.lock", "bun"),
            ("package-lock.json", "npm"),
        ):
            if (root / marker).is_file():
                return candidate
    return "<package-manager>"


def _pin_matches(value, version):
    """Resolve exact and straightforward caret/tilde pins. Leave other ranges to the package manager."""
    if not isinstance(value, str):
        return True
    spec = re.fullmatch(r"([~^=]?)(\d+\.\d+\.\d+)", value)
    if not spec:
        return True
    if spec[1] in ("", "="):
        return version == spec[2]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return False
    actual = tuple(map(int, version.split(".")))
    lower = tuple(map(int, spec[2].split(".")))
    count = 2 if spec[1] == "~" else next((i + 1 for i, n in enumerate(lower) if n), 3)
    return actual >= lower and actual[:count] == lower[:count]


def _npm(tool, project):
    package = tool["package"]
    program = tool["program"]
    for root in project["roots"]:
        modules = root / "node_modules"
        package_file = modules / package / "package.json"
        if package_file.is_file():
            version = _version(_mapping(package_file).get("version"))
            ready = program == "-" or _executable(modules / ".bin" / program)
            if not ready or not _pin_matches(project["deps"].get(package), version):
                return "declared", version
            return "project", version
    if package in project["deps"]:
        return "declared", UNKNOWN
    if project["bee_root"] and package in {
        "typescript",
        "vitest",
        "@playwright/test",
        "eslint",
        "axe-core",
    }:
        # A package with its own compiler pin must be chosen first.
        return "missing", UNKNOWN
    package_file = MODULES / package / "package.json"
    if package_file.is_file() and (program == "-" or _trusted(program)):
        return "installed", _version(_mapping(package_file).get("version"))
    return "missing", UNKNOWN


def _python(tool, project, versions):
    package = tool["package"]
    program = tool["program"]
    venv = project["venv"]
    version = project["python"].get(package)
    if version:
        if not _pin_matches(project["requires"].get(package), version):
            return "declared", version
        if program == "-" or _executable(venv / "bin" / program):
            return "project", version
        return "declared", version
    if package in project["requires"]:
        return "declared", UNKNOWN
    if package == "mypy":
        return "missing", UNKNOWN
    if package == "rope":
        dedicated = LOCAL / "share/agent-tools/rope"
        version = _python_packages(dedicated).get(package)
        if version and _executable(dedicated / "bin/python"):
            return "installed", version
        return "missing", UNKNOWN
    path = _trusted(program)
    if not path:
        return "missing", UNKNOWN
    if package == "pytest-xdist":
        version = _python_packages(path.resolve().parents[1]).get(package)
        return ("installed", version) if version else ("missing", UNKNOWN)
    return _binary(tool, versions)


def _binary(tool, versions):
    program = tool["program"]
    path = _trusted(program)
    if not path:
        return "missing", UNKNOWN
    cached = versions.get(program, {})
    if not isinstance(cached, dict) or cached.get("stamp") != _stamp(path):
        cached = {}
    if tool["source"] == "expert" and not cached.get("expert"):
        return "missing", UNKNOWN
    return "installed", _version(cached.get("version"))


def _resolve(tool, project, versions):
    source = tool["source"]
    if source == "npm":
        return _npm(tool, project)
    if source == "python":
        return _python(tool, project, versions)
    if source == "script":
        scripts = project["manifest"].get("scripts", {})
        if isinstance(scripts, dict) and isinstance(scripts.get(tool["package"]), str):
            lint = scripts[tool["package"]]
            version = UNKNOWN
            for package in ("eslint", "oxlint", "stylelint"):
                if _mentions(lint, package):
                    status, version = _npm(
                        {"program": package, "package": package}, project
                    )
                    if status == "declared":
                        return status, version
                    break
            return "project", version
        return "missing", UNKNOWN
    if source == "skill":
        for folder in (HOME / ".codex/skills", HOME / ".agents/skills"):
            if (folder / tool["package"] / "SKILL.md").is_file():
                return "installed", UNKNOWN
        return "optional", UNKNOWN
    if source == "optional":
        if tool["package"] == "openai-codemod" and _configured(
            "plugins", "codemod@openai-codemod"
        ):
            return "installed", UNKNOWN
        return "optional", UNKNOWN
    return _binary(tool, versions)


def _entry(tool, project, versions):
    record = {k: v for k, v in tool.items() if k not in ("activation", "terms")}
    try:
        status, version = _resolve(tool, project, versions)
    except (OSError, ValueError, RuntimeError):
        status, version = "missing", UNKNOWN
    record.update(
        status=status, version=version, available=status in ("project", "installed")
    )
    if status == "declared":
        record["constraints"] = (
            "Resolve missing or mismatched project dependency first. "
            + record["constraints"]
        )
    if status == "project" and tool["source"] == "npm" and tool["program"] != "-":
        record["invocation"] = (
            "Use the package-local binary for " + record["invocation"]
        )
    if tool["name"] in ("Pytest", "Pytest-xdist") and status == "installed":
        record["invocation"] = record["invocation"].removeprefix("python -m ")
    if tool["source"] == "script":
        record["invocation"] = record["invocation"].replace(
            "<package-manager>", project["manager"]
        )
    if tool["name"] == "gopls MCP" and not _configured(
        "mcp_servers", "gopls", default=True
    ):
        record["invocation"] = "gopls check <file.go>"
    if project["bee"] and tool["source"] != "skill":
        record["constraints"] = (
            "Bee Flow: bf-check or bf-queue for local checks. " + record["constraints"]
        )
    return record


def inventory(cwd: Path, refresh=False):
    """Read local tool status. refresh=True rechecks safe CLI version metadata."""
    versions = _refresh() if refresh else _mapping(VERSION_CACHE)
    project = _project(cwd)
    return [_entry(tool, project, versions) for tool in CATALOG]


def _mentions(text, term):
    term = term.casefold()
    return term in text and bool(
        re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text)
    )


def _score(tool, text, category, languages):
    name = tool["name"]
    explicit = _mentions(text, name) or (
        tool["program"] not in ("-", "go", "pytest", "playwright")
        and _mentions(text, tool["program"])
    )
    if name == "Just":
        explicit = _mentions(text, "justfile") or "just --" in text
    if name == "Codemod" and "openai codemod" in text:
        return 0
    if explicit:
        return 100
    if tool["activation"] == "named":
        return 100 if any(_mentions(text, t) for t in tool["terms"]) else 0
    if category not in tool["categories"]:
        return 0
    if "*" not in tool["languages"] and not languages.intersection(tool["languages"]):
        return 0
    intent = any(
        term in text and re.search(r"(?<!\w)" + re.escape(term), text)
        for term in tool["terms"]
    )
    if name == "Microsoft Playwright CLI" and (
        (
            category == "visual"
            and languages.intersection({"javascript", "typescript", "css"})
        )
        or (category in ("testing", "debugging") and "visual" in languages)
    ):
        intent = True
    if tool["activation"] == "intent" and not intent:
        return 0
    if name == "PGlite" and (
        "sqlite" in languages
        or any(x in text for x in ("lock", "wacht", "blokker", "extensie", "extension"))
    ):
        return 0
    if name == "Red Hat Ripwire" and category == "research" and not intent:
        return 0
    if (
        name == "AST-Grep"
        and not languages.intersection(
            {"typescript", "javascript", "go", "cpp", "rust", "python", "css"}
        )
        and not intent
    ):
        return 0
    if name == "Codemod" and category == "refactor" and not intent:
        return 0
    if (
        name == "PGlite"
        and "postgresql" in languages
        and category == "migration"
        and not intent
    ):
        return 0
    if name == "Astral ty" and "mypy" in text:
        return 0
    if (
        name == "Microsoft Playwright CLI"
        and "cpp" in languages
        and not _mentions(text, "browser")
    ):
        return 0
    return (35 if intent else 0) + (3 if "*" in tool["languages"] else 10)


def select(text: str, cwd: Path, category: str, languages: list[str], limit: int = 4):
    """Rank offline recommendations. Tool output never includes prompt fragments."""
    if limit <= 0:
        return []
    text = text[:8192].casefold()
    langs = {lang.casefold() for lang in languages}
    if category == "visual" or matches(text, FUNCTIONAL):
        langs.add("visual")
    project = _project(cwd, text)
    versions = _mapping(VERSION_CACHE)
    ranked = []
    for tool in CATALOG:
        score = _score(tool, text, category, langs)
        if not score:
            continue
        row = _entry(tool, project, versions)
        if not row["available"]:
            continue
        if (
            tool["activation"] == "project"
            and row["status"] != "project"
            and score < 100
            and tool["source"] != "recipe"
        ):
            continue
        if tool["source"] == "recipe" and not project["just"] and score < 100:
            continue
        if row["status"] == "project":
            score += 5
        if row["name"] == "Fallow":
            if re.search(r"duplica|duplicatie", text):
                row["invocation"] = "fallow duplication"
            elif re.search(r"unused|ongebruikt|dead code|dode code", text):
                row["invocation"] = "fallow dead-code"
            elif category == "review":
                row["invocation"] = "fallow audit --base <base-ref>"
        if row["name"] == "Atlas" and category == "migration":
            score += 8
        if (
            tool["name"] in ("go test", "Pytest", "Vitest", "Cargo Nextest")
            and category == "testing"
        ):
            score += 12
        ranked.append((score, row))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    ordered = [row for _, row in ranked]
    if any(row["name"] == "Pytest-xdist" for row in ordered):
        ordered = [row for row in ordered if row["name"] != "Pytest"]
    if any(row["name"] == "Mypy" for row in ordered):
        ordered = [row for row in ordered if row["name"] != "Astral ty"]
    return ordered[:limit]
