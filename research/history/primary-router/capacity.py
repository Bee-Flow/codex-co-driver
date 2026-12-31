"""Read-only admission estimates. Actual Bee Flow CPU and output leases belong to bf-queue."""

import fcntl
import importlib.util
import json
import os
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import discovery
import host5
from discovery import HOME

DISK_HELPER = Path(os.environ.get("CO_DRIVER_DISK_HELPER", "agent-disk.py"))
GIB = 2**30
_SAMPLE_LOCK = threading.Lock()
_DISK_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}


def _unknown_disk(path):
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return {"free_GiB": None, "status": "unknown"}
    # A missing helper cannot prove metadata health. Preserve hard free-space limits.
    return {
        "free_GiB": round(free / GIB, 2),
        "status": "critical"
        if free < 2 * GIB
        else "high"
        if free < 10 * GIB
        else "unknown",
    }


def preflight(cwd, timeout=2):
    """Fresh, isolated helper invocation for managed heavy work. Never use a cached permit."""
    if DISK_HELPER.is_file():
        try:
            result = json.loads(
                subprocess.check_output(
                    ["/usr/bin/python3", "-I", "-B", str(DISK_HELPER), "."],
                    cwd=cwd,
                    env=_DISK_ENV,
                    timeout=timeout,
                    stderr=subprocess.DEVNULL,
                )
            )
            return _checked_disk(result, cwd)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return _unknown_disk(cwd)


def _checked_disk(result, cwd):
    if (
        isinstance(result, dict)
        and result.get("status") in ("ok", "watch", "high", "critical")
        and type(result.get("free_GiB")) in (float, int)
        and 0 <= result["free_GiB"] < float("inf")
        and (
            result.get("fs") != "btrfs"
            or (
                type(result.get("metadata_pct")) in (float, int)
                and 0 <= result["metadata_pct"] <= 100
            )
        )
    ):
        return {k: v for k, v in result.items() if k not in {"path", "detail"}}
    return _unknown_disk(cwd)


def disk_report(path):
    """Reuse the original helper for lightweight status only. Keep the process environment intact."""
    if DISK_HELPER.is_file():
        try:
            spec = importlib.util.spec_from_file_location("agent_disk", DISK_HELPER)
            if spec is not None and spec.loader is not None:
                helper = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(helper)
                vars(helper)["ENV"] = _DISK_ENV.copy()
                return _checked_disk(helper.report(path), path)
        except (
            OSError,
            ValueError,
            TypeError,
            SyntaxError,
            ImportError,
            AttributeError,
            subprocess.SubprocessError,
        ):
            pass
    return _unknown_disk(path)


def pressure(kind):
    try:
        return float(Path("/proc/pressure", kind).read_text().split()[1].split("=")[1])
    except (OSError, IndexError, ValueError):
        return None


def memory():
    fields = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        fields[key] = int(value.split()[0]) / 2**20
    return {
        key: round(fields[key], 2)
        for key in ("MemTotal", "MemAvailable", "SwapFree", "SwapTotal")
    }


def gpu():
    for path in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
        try:
            return int(path.read_text())
        except (OSError, ValueError):
            continue


def compute_pressure(previous=None):
    """Aggregate only process counts and AMD driver byte counters. GTT shares host RAM."""
    previous = previous or {}
    now = time.monotonic()
    scanned = previous.get("scanned", 0)
    if 0 <= now - scanned < 15 and previous.get("workloads"):
        workloads = previous["workloads"]
    else:
        workloads = host5.inventory()
        scanned = now
    builds = workloads.get("build", 0) + workloads.get("test", 0)
    counters = {}
    for path in Path("/sys/class/drm").glob("card*/device/mem_info_*"):
        if path.name in (
            "mem_info_gtt_total",
            "mem_info_gtt_used",
            "mem_info_vram_total",
            "mem_info_vram_used",
        ):
            try:
                counters[path.name[9:]] = round(int(path.read_text()) / GIB, 2)
            except (OSError, ValueError):
                continue
    return {
        "build_processes": builds,
        "gpu_memory_gib": counters,
        "workloads": workloads,
        "scanned": scanned,
    }


def _measure(previous):
    raw = host5.counters()
    host = {
        **compute_pressure(previous),
        **host5.delta(previous.get("counters", {}), raw),
        "load": round(os.getloadavg()[0], 2),
        "host_cpus": os.cpu_count() or len(os.sched_getaffinity(0)),
        "memory_gib": memory(),
        "gpu_busy_percent": gpu(),
        "psi10": {k: pressure(k) for k in ("memory", "cpu", "io")},
        "fetched": time.time(),
        "counters": raw,
    }
    host.update(host5.adapt(host, previous, raw["t"]))
    return host


def _public(host):
    return {k: v for k, v in host.items() if k not in {"counters", "holds", "scanned"}}


def sample(cwd):
    """A one-off snapshot for explicit diagnostics and eligibility checks."""
    return dict(_public(_measure({})), disk=disk_report(cwd))


@contextmanager
def _sample_guard(path):
    # discovery.save uses a PID-local temporary filename. Bound local contention
    # and never wait on another process's file lock for a hardware estimate.
    if not _SAMPLE_LOCK.acquire(timeout=0.025):
        raise TimeoutError("Host sampler busy")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
    finally:
        _SAMPLE_LOCK.release()


def _record_drop(host):
    """Persist only a lower bound transition, without extending sensor freshness."""
    path = discovery.STATE / "host5.json"
    with _sample_guard(path):
        current = discovery.read(path, {})
        if current and host5.limit(host) < current.get("adaptive_limit", 4):
            current.update(host5.adapt(host, current, time.monotonic()))
            discovery.save(path, current)


def cached(name, load, ttl):
    """Reuse the local store. A busy producer cannot block a routing or queue deadline."""
    path = discovery.STATE / f"{name}.json"

    def fresh():
        data = discovery.read(path, {})
        if isinstance(data, dict) and 0 <= time.time() - data.get("fetched", 0) < ttl:
            return data
        return None

    value = fresh()
    if value is not None:
        return value
    with _sample_guard(path):
        value = fresh()
        if value is None:
            value = load()
            discovery.save(path, value)
        return value


def _recent(name, load, ttl):
    data = cached(name, load, ttl)
    if "fetched" in data and not 0 <= time.time() - data["fetched"] <= ttl:
        raise ValueError("Expired host observation")
    return data


def resources(cwd, *, disk=None):
    # Share machine-wide state across filesystems. Never cache affinity or action rights.
    try:
        host = _recent(
            "host5",
            lambda: _measure(discovery.read(discovery.STATE / "host5.json", {})),
            4,
        )
        if "load" not in host or "memory_gib" not in host:
            raise ValueError("Host data unavailable")
        host = _public(host)
        if disk is None:
            disk = _recent(
                f"volume5-{cwd.stat().st_dev}",
                lambda: {"fetched": time.time(), "disk": disk_report(cwd)},
                15,
            )["disk"]
        if not isinstance(disk, dict) or not disk.get("status"):
            raise ValueError("Volume data unavailable")
        host["disk"] = disk
        # Recheck short-lived pressure between preview and commit without another scan.
        host.update(
            memory_gib=memory(), psi10={k: pressure(k) for k in ("memory", "cpu", "io")}
        )
        limit = host5.limit(host)
        if limit < host.get("adaptive_limit", 4):
            _record_drop(host)
        host["adaptive_limit"] = min(host.get("adaptive_limit", 4), limit)
    except (
        OSError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        ValueError,
        subprocess.SubprocessError,
    ):
        host = {
            "load": os.cpu_count() or 1,
            "memory_gib": {"MemAvailable": 0},
            "psi10": dict.fromkeys(("memory", "cpu", "io")),
            "disk": _unknown_disk(cwd),
            "gpu_busy_percent": None,
            "adaptive_limit": 1,
            "unavailable": True,
        }
    host.update(
        logical_cpus=len(os.sched_getaffinity(0)),
        host_cpus=host.get("host_cpus")
        or os.cpu_count()
        or len(os.sched_getaffinity(0)),
    )
    return host


def width(host, parallel, writing, mode, budget_low):
    """Count simultaneous workers including the lead. Never fork just to fill slots."""
    disk = host.get("disk") or {}
    if (
        mode == "eco"
        or budget_low
        or disk.get("status") not in ("ok", "watch")
        or (disk.get("metadata_pct") or 0) >= 95
    ):
        return 1
    cap = min(
        host.get("logical_cpus") or 1,
        2 if writing or disk["status"] == "watch" else 4,
        host.get("adaptive_limit", 4),
        host5.limit(host),
    )
    active = host.get("active_lanes")
    if active is not None:
        cap = min(cap, max(1, 4 - active))
    return max(1, min(cap, parallel))


def monitor():
    """Only copy aggregate quantities, never titles or repository names."""
    info = {}
    try:
        data = json.loads(
            subprocess.check_output(
                [HOME / ".local/bin/t3-desk", "--json"],
                stderr=subprocess.DEVNULL,
                timeout=6,
            )
        )
        info["activity"] = data["restart"]
        info["last_day"] = data["total"]
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        info["activity"] = "unavailable"
    try:
        queue = subprocess.check_output(
            [HOME / ".local/bin/bf-check", "queue"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=4,
        )
        info["bee_flow_queue"] = "idle" if "No managed checks" in queue else "busy"
    except (OSError, subprocess.SubprocessError):
        info["bee_flow_queue"] = "unknown"
    return info


def _cpu_snapshot(proc):
    """Record scheduler ticks only. A start tick distinguishes reused PIDs."""
    line = (proc / "stat").read_text().splitlines()[0].split()
    if line[0] != "cpu" or len(line) < 8:
        raise ValueError("Linux CPU counters unavailable.")
    counters = [int(item) for item in line[1:9]]
    elapsed = sum(counters)
    working = elapsed - counters[3] - counters[4]
    ticks = {}
    for stat in proc.glob("[0-9]*/stat"):
        try:
            raw = stat.read_bytes()
            # Process names can contain whitespace and closing parentheses.
            head, _, tail = raw.rpartition(b")")
            fields = tail.split()
            ident = (int(stat.parent.name), int(fields[19]))
            label = head.partition(b"(")[2].decode(errors="replace")[:32]
            safe = "".join(
                c if c.isascii() and (c.isalnum() or c in ".+_-") else "_"
                for c in label
            )
            ticks[ident] = (int(fields[11]) + int(fields[12]), safe)
        except (IndexError, ValueError, OSError):
            continue
    return elapsed, working, ticks


def _cpu_delta(before, after, duration, clock_ticks, count):
    elapsed = after[0] - before[0]
    if elapsed <= 0 or duration <= 0 or clock_ticks <= 0:
        raise ValueError("No elapsed CPU time.")
    rows = []
    for ident, (ticks, name) in after[2].items():
        if ident not in before[2]:
            continue
        consumed = ticks - before[2][ident][0]
        if consumed <= 0:
            continue
        rows.append(
            {
                "process": name,
                "pid": ident[0],
                "one_cpu_pct": round(100 * consumed / clock_ticks / duration, 1),
                "host_pct": round(100 * consumed / elapsed, 2),
            }
        )
    return {
        "sample_seconds": round(duration, 3),
        "logical_cpus": count,
        "host_busy_pct": round(100 * (after[1] - before[1]) / elapsed, 1),
        "gpu_busy_pct": gpu(),
        "top": sorted(rows, key=lambda r: r["one_cpu_pct"], reverse=True)[:10],
    }


def cpu_sample(seconds):
    """One bounded foreground measurement, without keeping process or command history."""
    if not 0.25 <= seconds <= 10:
        raise ValueError("Choose a sampling interval of 0.25 to 10 seconds.")
    root = Path("/proc")
    first = _cpu_snapshot(root)
    start = time.monotonic()
    time.sleep(seconds)
    last = _cpu_snapshot(root)
    return _cpu_delta(
        first, last, time.monotonic() - start, os.sysconf("SC_CLK_TCK"), os.cpu_count()
    )


def read_only_mount(cwd):
    """Negative evidence only. A writable mount does not establish sandbox access."""
    try:
        return bool(os.statvfs(cwd).f_flag & os.ST_RDONLY)
    except (OSError, TypeError, AttributeError):
        return None
