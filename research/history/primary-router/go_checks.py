"""Plan fresh, native Office-Go package tests without executing project scripts."""

import os
import re
from pathlib import Path

# Exclude browser-only, untested and opt-in database, media and load suites.
PACKAGES = {
    "internal/agenda",
    "internal/client",
    "internal/compare",
    "internal/doclimit",
    "internal/edits",
    "internal/federation",
    "internal/format",
    "internal/ical",
    "internal/inbox",
    "internal/live",
    "internal/mailbox",
    "internal/meeting",
    "internal/merge",
    "internal/model",
    "internal/reports",
    "internal/syncer",
    "internal/tasklist",
    "internal/tenancy",
    "internal/thumbnail",
    "internal/ui",
    "internal/editors/board",
    "internal/editors/docs",
    "internal/editors/forms",
    "internal/editors/lists",
    "internal/editors/notes",
    "internal/editors/planner",
    "internal/editors/sheets",
    "internal/editors/slides",
}
# The host runner cannot verify target-specific files such as *_js_test.go.
TARGET = re.compile(
    r"_(?:aix|android|darwin|dragonfly|freebsd|hurd|illumos|ios|js|linux|nacl|netbsd|"
    r"openbsd|plan9|solaris|wasip1|windows|zos|386|amd64p32|amd64|arm(?:64)?(?:be)?|"
    r"loong64|mips(?:64(?:p32)?)?(?:le)?|ppc(?:64(?:le)?)?|riscv(?:64)?|s390x?|"
    r"sparc(?:64)?|wasm)(?:_test)?\.go$"
)


def _checkout(root: Path, common: Path) -> bool:
    if common != Path.home() / "Projects/Office-Go/.git" or not common.is_dir():
        return False
    marker = root / ".git"
    if root != root.resolve() or marker.is_symlink() or common != common.resolve():
        return False
    if marker == common:
        return True
    # A linked checkout must also be registered by the trusted main checkout.
    if not marker.is_file():
        return False
    link = marker.read_text().strip()
    admin = Path(link.removeprefix("gitdir: "))
    return (
        link.startswith("gitdir: ")
        and admin.parent == common / "worktrees"
        and admin.resolve() == admin
        and (admin / "gitdir").read_text().strip() == str(marker)
    )


def _native(path: Path) -> bool:
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*\.go", path.name) or TARGET.search(
        path.name
    ):
        return False
    if path.resolve() != path or not path.is_file():
        return False
    source = path.read_bytes()
    if re.search(
        rb"(?m)^[ \t]*//[ \t]*(?:go:build|\+build)\b",
        source.removeprefix(b"\xef\xbb\xbf"),
    ):
        return False
    return not path.name.endswith("_test.go") or bool(
        re.search(rb"(?m)^func Test[A-Z_]\w*\(", source)
    )


def plan(root: Path, common: Path, paths: list[str]) -> list[list[str]]:
    """Return one bounded package invocation only when all changes are mapped."""
    try:
        if not paths or not _checkout(root, common):
            return []
        module = root / "go.mod"
        if (
            module.is_symlink()
            or not module.is_file()
            or (root / "go.sum").is_symlink()
        ):
            return []
        manifest = module.read_bytes()
        if not manifest.startswith(b"module folio\n") or re.search(
            rb"(?m)^\s*replace\b", manifest
        ):
            return []
        packages = set()
        manifest_changed = False
        for name in paths:
            if name in ("go.mod", "go.sum"):
                manifest_changed = True
                continue
            path = Path(name)
            package = str(path.parent)
            if package not in PACKAGES or str(path) != name or not _native(root / path):
                return []
            packages.add(package)
        for package in packages:
            folder = root / package
            if not any(_native(test) for test in folder.glob("*_test.go")):
                return []
            while folder != root:
                if (folder / "go.mod").exists():
                    return []
                folder = folder.parent
    except (OSError, ValueError):
        return []
    checks = [["/usr/bin/go", "mod", "verify"]] if manifest_changed else []
    if not packages:
        return checks
    targets = ["./" + package for package in sorted(packages)]
    return checks + [
        [
            "/usr/bin/go",
            "test",
            "-mod=readonly",
            "-p",
            "1",
            "-parallel",
            "1",
            "-count=1",
            *targets,
        ]
    ]


def isolated(
    root: Path, command: list[str], cpus: int
) -> tuple[list[str], dict[str, str]]:
    """Run only Office-Go checks with a read-only checkout, no network and an empty home."""
    cache = Path.home() / ".cache/go-build"
    modules = Path.home() / "go/pkg/mod"
    if not all(p.is_dir() and p.resolve() == p for p in (cache, modules, root)):
        raise ValueError("Offline Go inputs unavailable")
    environment = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": "/tmp",
        "GOENV": "off",
        "GOWORK": "off",
        "GOFLAGS": "",
        "GOTOOLCHAIN": "local",
        "GOPROXY": "off",
        "GONOPROXY": "none",
        "GOCACHE": "/cache",
        "GOMODCACHE": "/modules",
        "GOMAXPROCS": str(min(2, cpus)),
        "GOTELEMETRY": "off",
    }
    argv = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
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
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        os.fspath(root),
        "/project",
        "--ro-bind",
        os.fspath(modules),
        "/modules",
        "--bind",
        os.fspath(cache),
        "/cache",
        "--chdir",
        "/project",
        "--",
        *command,
    ]
    return argv, environment
