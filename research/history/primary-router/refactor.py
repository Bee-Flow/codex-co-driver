"""Bounded Git-index evidence and per-job working-tree contract checks."""

import hashlib
import json
import os
import re
import subprocess
import tomllib
from collections import Counter, defaultdict
from itertools import combinations, islice
from pathlib import Path, PurePosixPath

import history

INDEX_BYTES = 12 * 1024 * 1024
MAX_FILES = 80_000
MANIFEST_BYTES = 256 * 1024
MAX_MANIFESTS = 96
TOTAL_MANIFEST_BYTES = 4 * 1024 * 1024
PACKAGES_SHOWN = 32
MANIFESTS = {"package.json", "go.mod", "Cargo.toml", "pyproject.toml", "CMakeLists.txt"}
EXCLUDED = {
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "target",
    "dist",
    "build",
    "__pycache__",
    "coverage",
}
LANGUAGES = {
    "typescript": {"ts", "tsx", "mts", "cts"},
    "javascript": {"js", "jsx", "mjs", "cjs", "vue", "svelte"},
    "python": {"py", "pyi"},
    "go": {"go"},
    "rust": {"rs"},
    "cpp": {"cpp", "cxx", "cc", "cppm", "h", "hpp", "c", "qml"},
    "sql": {"sql", "prisma"},
    "css": {"css", "scss", "less"},
}
EXTENSIONS = {
    suffix: name for name, suffixes in LANGUAGES.items() for suffix in suffixes
}
TEST = re.compile(
    r"(^|/)(__tests__|tests?|specs?|e2e)/|(^|/)test_|[._-](test|spec)\.", re.IGNORECASE
)
INTERFACE = re.compile(
    r"(^|/)(api|contracts?|schema|include|public|migrations?)/"
    r"|(^|/)(index|__init__|lib|openapi|swagger|schema)\."
    r"|\.(d\.ts|pyi|proto|graphql|gql|prisma|sql|h|hpp)$",
    re.IGNORECASE,
)
GIT = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false"]


def _git(cwd, args, data=None):
    return subprocess.run(
        GIT + args,
        cwd=cwd,
        input=data,
        capture_output=True,
        check=True,
        timeout=8,
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1"),
    ).stdout


def _index(root, warnings):
    # Read a prefix only. A gitlink is a separate repository and symlinks are never followed.
    with subprocess.Popen(
        GIT + ["ls-files", "--stage", "-z"],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        assert proc.stdout is not None
        output = proc.stdout.read(INDEX_BYTES + 1)
        if len(output) > INDEX_BYTES:
            proc.terminate()
            warnings.add("Index prefix only. Split the review into smaller scopes.")
        elif proc.wait(timeout=8):
            raise RuntimeError("git ls-files failed")
    files = {}
    records = output.split(b"\0", MAX_FILES + 1)
    if len(records) > MAX_FILES + 1:
        warnings.add("File count limit reached.")
    for row in records[: min(len(records) - 1, MAX_FILES)]:
        metadata, raw_path = row.split(b"\t", 1)
        mode, digest, stage = metadata.split()
        if stage != b"0":
            warnings.add(
                "Unmerged entries omitted. Resolve ownership and conflicts first."
            )
            continue
        if mode not in (b"100644", b"100755"):
            continue
        path = PurePosixPath(os.fsdecode(raw_path))
        if not EXCLUDED.intersection(path.parts):
            files[path] = digest
    return files


def _manifest_data(root, oids, warnings):
    """Fetch only small manifest blobs. Never evaluate repository configuration or scripts."""
    if not oids:
        return {}
    if len(oids) > MAX_MANIFESTS:
        warnings.add("Manifest count limit reached.")
    wanted = list(dict.fromkeys(oids[:MAX_MANIFESTS]))
    sizes = _git(
        root, ["cat-file", "--batch-check=%(objectsize)"], b"\n".join(wanted) + b"\n"
    )
    remaining = TOTAL_MANIFEST_BYTES
    kept = []
    for oid, size in zip(wanted, sizes.splitlines(), strict=True):
        if not size.isdigit() or int(size) > min(MANIFEST_BYTES, remaining):
            warnings.add("Some manifests were unavailable or too large.")
            continue
        remaining -= int(size)
        kept.append(oid)
    if not kept:
        return {}
    data = _git(root, ["cat-file", "--batch"], b"\n".join(kept) + b"\n")
    offset = 0
    result = {}
    for oid in kept:
        end = data.index(b"\n", offset)
        key, kind, size = data[offset:end].split()
        if key != oid or kind != b"blob":
            raise ValueError("Invalid manifest entry")
        offset = end + 1
        result[oid] = data[offset : offset + int(size)].decode("utf-8", "replace")
        offset += int(size) + 1
    return result


def _dependencies(name, source):
    if name == "go.mod":
        module = re.search(r"(?m)^module\s+(\S+)", source)
        return module[1] if module else "", set(
            re.findall(r"(?m)^\s*(?:require\s+)?(\S+)\s+v\d", source)
        )
    if name == "package.json":
        document = json.loads(source)
        fields = [
            "dependencies",
            "devDependencies",
            "peerDependencies",
            "optionalDependencies",
        ]
        return document.get("name", ""), {
            key for field in fields for key in document.get(field, {})
        }
    document = tomllib.loads(source)
    if name == "Cargo.toml":
        fields = ["dependencies", "dev-dependencies", "build-dependencies"]
        dependencies = {
            entry.get("package", key) if isinstance(entry, dict) else key
            for field in fields
            for key, entry in document.get(field, {}).items()
        }
        return document.get("package", {}).get("name", ""), dependencies
    project = document.get("project", {})
    dependencies = set()
    for requirement in project.get("dependencies", []):
        match = re.match(r"[\w.-]+", requirement)
        if match:
            dependencies.add(match[0].lower().replace("_", "-"))
    return project.get("name", "").lower().replace("_", "-"), dependencies


def _graph(root, manifests, warnings):
    packages = {path.parent for path in manifests}
    data = _manifest_data(
        root,
        [digest for p, digest in manifests.items() if p.name != "CMakeLists.txt"],
        warnings,
    )
    owners = defaultdict(set)
    references = defaultdict(set)
    supported = ((p, oid) for p, oid in manifests.items() if p.name != "CMakeLists.txt")
    for path, digest in islice(supported, MAX_MANIFESTS):
        if digest not in data:
            continue
        try:
            name, deps = _dependencies(path.name, data[digest])
            if name:
                owners[path.name, name].add(path.parent)
            references[path.parent].update((path.name, dep) for dep in deps)
        except (ValueError, AttributeError, TypeError, RecursionError):
            warnings.add("At least one package manifest could not be interpreted.")
    edges = defaultdict(set)
    for package, refs in references.items():
        for ref in refs:
            edges[package].update(owners.get(ref, set()) - {package})
    named = {package for group in owners.values() for package in group}
    if any(len(group) > 1 for group in owners.values()):
        warnings.add("Duplicate package names make the dependency graph ambiguous.")
    return packages, named, edges


def _parallel(named, edges):
    # Shared downstream dependencies can hide a common mutable resource.
    footprints = {}
    for package in sorted(named)[:PACKAGES_SHOWN]:
        pending = [package]
        reached = set()
        while pending:
            node = pending.pop()
            if node not in reached:
                reached.add(node)
                pending.extend(edges[node] - reached)
        # A dependency in a parent package may own a nested package's work area.
        ancestors = {parent for node in reached for parent in node.parents}
        footprints[package] = (reached, ancestors)
    pairs = []
    for left, right in combinations(footprints, 2):
        left_deps, left_ancestors = footprints[left]
        right_deps, right_ancestors = footprints[right]
        if not left_deps.isdisjoint(right_ancestors) or not right_deps.isdisjoint(
            left_ancestors
        ):
            continue
        if left_deps.isdisjoint(right_deps):
            pairs.append([str(left), str(right)])
            if len(pairs) == 8:
                break
    return pairs


def _checks(languages, bee):
    if bee:
        return [
            "bf-check queue",
            "bf-check verify <changed-paths>",
            "bf-queue <package-or-all> -- <additional-project-check>",
            "Run all mandatory package gates with scheduler-assigned parallelism.",
        ]
    checks = {
        "go": "go test ./<affected-package>",
        "python": "Run the project's pytest target in its pinned environment.",
        "rust": "cargo test -p <package>",
        "cpp": "ctest --test-dir <configured-build-dir>",
        "sql": "Verify migration and data invariants on a disposable project-version database.",
        "css": "Run the existing accessibility and screenshot checks.",
    }
    commands = ["git status --short", "git diff --check"]
    if {"javascript", "typescript"} & languages:
        commands.append(
            "Run the pinned package manager's lint, typecheck and test scripts."
        )
    commands.extend(checks[key] for key in checks if key in languages)
    return commands


def _transformations(languages):
    choices = {
        "typescript": "ts-morph for typed references, Codemod JSSG for repeated syntax",
        "javascript": "Codemod JSSG with fixture tests and --dry-run",
        "go": "gopls references and go fix -diff for supported fixes",
        "python": "Rope rename preview and AST-Grep for repeated syntax",
        "sql": "Versioned migration with schema and row-invariant checks",
        "rust": "AST-Grep with cargo test and doctests",
        "cpp": "AST-Grep with compile commands and relevant Clazy checks",
        "css": "Project CSS transformation with visual comparison",
    }
    return [choices[key] for key in choices if key in languages]


def plan(cwd: Path) -> dict:
    """Return a transient map. Callers must keep paths out of routing telemetry."""
    try:
        return _snapshot(cwd)[2]
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return {
            "status": "unavailable",
            "reason": "Git index or required metadata unavailable.",
        }


def _snapshot(cwd):
    warnings = set()
    root = Path(
        os.fsdecode(_git(cwd, ["rev-parse", "--show-toplevel"]).removesuffix(b"\n"))
    ).resolve()
    files = _index(root, warnings)
    empty_blob = _git(root, ["hash-object", "--stdin"], b"").strip() if files else b""
    manifests = {p: oid for p, oid in files.items() if p.name in MANIFESTS}
    packages, named, edges = _graph(root, manifests, warnings)
    package_sizes = Counter()
    directories = Counter()
    test_counts = Counter()
    languages = Counter()
    contracts = []
    groups = defaultdict(list)
    for path, digest in files.items():
        directories[path.parts[0] if len(path.parts) > 1 else "."] += 1
        package = next((p for p in path.parents if p in packages), PurePosixPath("."))
        package_sizes[package] += 1
        language = EXTENSIONS.get(path.suffix[1:].lower())
        if language:
            languages[language] += 1
        is_test = bool(language and TEST.search(str(path)))
        if is_test:
            test_counts[package] += 1
        elif path in manifests or INTERFACE.search(str(path)):
            contracts.append(str(path))
        if language and not is_test and digest != empty_blob:
            groups[digest].append(str(path))
    duplicates = sorted(
        (paths for paths in groups.values() if len(paths) > 1), key=len, reverse=True
    )
    bee = (
        root.name.lower().startswith("bee-flow")
        or {
            PurePosixPath("server/package.json"),
            PurePosixPath("agent-hub/package.json"),
        }
        <= manifests.keys()
    )
    return (
        root,
        files,
        {
            "status": "partial" if warnings else "ok",
            "coverage": "Git index, excluding vendor and build trees. Verify unstaged and untracked changes separately.",
            "warnings": sorted(warnings),
            "metrics": {
                "files": len(files),
                "languages": dict(languages),
                "test_files": sum(test_counts.values()),
                "package_scopes": len(package_sizes),
                "candidate_contracts": len(contracts),
                "declared_local_edges": sum(map(len, edges.values())),
                "exact_duplicate_groups": len(duplicates),
                "additional_copies": sum(len(g) - 1 for g in duplicates),
            },
            "top_level_files": dict(directories.most_common(16)),
            "packages": [
                {
                    "path": str(path),
                    "files": count,
                    "test_files": test_counts[path],
                    "depends_on": sorted(map(str, edges[path]))[:12],
                }
                for path, count in package_sizes.most_common(PACKAGES_SHOWN)
            ],
            "parallel_candidates": [] if warnings else _parallel(named, edges),
            "parallel_allowed": False,
            "contract_paths": contracts[:24],
            "exact_duplicates": [group[:6] for group in duplicates[:8]],
            "checks": _checks(set(languages), bee),
            "transformations": _transformations(languages),
            "gates": [
                "Compare working changes, public interfaces, dependencies and mandatory tests with the map.",
                "Establish a behavioral baseline and freeze shared contracts before splitting work.",
                "Confirm exclusive ownership and independent resources before any parallel writes.",
                "Test a reusable transformation on fixtures and one slice, then verify idempotence.",
                "Compare behavior, API, accessibility, data and metrics after each slice and integration.",
                "Complete mandatory checks and obtain independent review of the final revision.",
            ],
        },
    )


def _unstaged(root):
    try:
        _git(
            root,
            [
                "diff-files",
                "--quiet",
                "--no-ext-diff",
                "--no-textconv",
                "--ignore-submodules=all",
            ],
        )
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        return True
    return False


def _path_key(path):
    return hashlib.sha256(os.fsencode(path)).hexdigest()


def _contracts(root, files, keys):
    """Recover selected names from the current index without saving their spelling."""
    result = {}
    for relative in files:
        key = _path_key(relative)
        if key not in keys:
            continue
        path = root / relative
        try:
            if path.resolve(strict=True) != path or not path.is_file():
                continue
            with path.open("rb") as stream:
                result[key] = hashlib.file_digest(stream, "sha256").hexdigest()
        except (OSError, RuntimeError):
            continue
    return result


def stage(db, job_id, cwd: Path, step: str, contracts: list[str]) -> dict:
    """Bind the baseline to one checkout and check the agreed files in that checkout."""
    job = history.get(db, job_id)
    if step not in ("baseline", "freeze", "verify", "compare"):
        raise ValueError("Unknown refactor step.")
    if bool(contracts) != (step == "freeze"):
        raise ValueError(
            "Declare one or more tracked files with --contract only at freeze."
        )
    try:
        root, files, report = _snapshot(cwd)
        unstaged = _unstaged(root)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise ValueError("Git index or working tree unavailable.") from None
    tree = _path_key(root)
    metrics = report["metrics"]
    current = {key: value for key, value in metrics.items() if type(value) is int}
    current.update(
        {f"{lang}_files": metrics["languages"].get(lang, 0) for lang in LANGUAGES}
    )
    current.update(unstaged=int(unstaged), index_complete=int(report["status"] == "ok"))
    db.execute("""CREATE TABLE IF NOT EXISTS refactor_stages(
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        worktree TEXT NOT NULL, before_metrics TEXT NOT NULL, after_metrics TEXT,
        contracts TEXT NOT NULL DEFAULT '{}', contracts_ok INTEGER NOT NULL DEFAULT 1
    )""")
    if step == "baseline":
        db.execute(
            """INSERT INTO refactor_stages(job,worktree,before_metrics)
            VALUES(?,?,?) ON CONFLICT(job) DO NOTHING""",
            (job_id, tree, json.dumps(current)),
        )
    row = db.execute("SELECT * FROM refactor_stages WHERE job=?", (job_id,)).fetchone()
    if not row:
        raise ValueError("Run the refactor baseline for this job first.")
    match = row["worktree"] == tree
    frozen = json.loads(row["contracts"])
    before = json.loads(row["before_metrics"])
    if match and step == "freeze":
        requested = {PurePosixPath(name) for name in contracts}
        if not requested.issubset(files):
            raise ValueError(
                "Each contract must be a tracked regular file relative to the Git root."
            )
        frozen = _contracts(root, requested, {_path_key(path) for path in requested})
        if len(frozen) != len(requested):
            raise ValueError(
                "A contract is missing, unreadable or a symlink. Freeze unchanged."
            )
        intact = True
    else:
        intact = match and (not frozen or _contracts(root, files, frozen) == frozen)
    if match and step != "baseline":
        after = json.dumps(current) if step == "compare" else None
        updated = db.execute(
            """UPDATE refactor_stages SET contracts=?, contracts_ok=?,
            after_metrics=CASE WHEN ?='verify' AND ? THEN after_metrics ELSE ? END
            WHERE job=? AND contracts=?""",
            (
                json.dumps(frozen),
                int(intact),
                step,
                int(intact),
                after,
                job_id,
                row["contracts"],
            ),
        )
        if not updated.rowcount:
            raise ValueError(
                "Contract agreement changed concurrently. Check the current agreement."
            )
    complete = before["index_complete"] and current["index_complete"]
    pairs = (
        report["parallel_candidates"]
        if intact and frozen and complete and job["slots"] > 1
        else []
    )
    reason = ""
    if not match:
        reason = "Return to the worktree that recorded the baseline."
    elif not intact:
        reason = "A contract changed or disappeared. Pause and reconcile before an explicit freeze."
    elif not frozen:
        reason = "Serial work only. No shared contracts were frozen."
    elif not pairs:
        reason = (
            "Serial work only. Check map completeness, independent scopes and capacity."
        )
    return {
        "step": step,
        "ok": intact,
        "reason": reason,
        "worktree_match": match,
        "contracts_frozen": len(frozen),
        "contracts_ok": intact,
        "parallel_allowed": bool(pairs),
        "parallel_candidates": pairs,
        "unstaged": unstaged,
        "index_status": report["status"],
        "before": before,
        "after": current if match else None,
        "delta": {k: v - before[k] for k, v in current.items()} if match else None,
    }
