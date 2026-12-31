"""Small Linux counter snapshots. No sampler thread, command lines or PID history."""

import math
import os
import re
import time
from pathlib import Path

WORKLOADS = {
    "build": {
        "rustc",
        "go",
        "cc1",
        "cc1plus",
        "cargo",
        "tsc",
        "bun",
        "ld.lld",
        "ninja",
        "esbuild",
        "cmake",
        "gcc",
        "javac",
    },
    "test": {"pytest", "vitest", "jest", "playwright"},
    "containers": {"dockerd", "containerd", "containerd-shim", "podman"},
    "database": {"postgres", "mysqld", "mariadbd", "redis-server", "mongod"},
    "codex": {"codex"},
    "t3": {"t3code"},
}
GROUP = {name: k for k, names in WORKLOADS.items() for name in names}


def inventory(proc=Path("/proc")):
    """Process counts are hints only. Idle databases and app windows get no lane."""
    counts = dict.fromkeys(WORKLOADS, 0)
    try:
        with os.scandir(proc) as entries:
            for e in entries:
                if not e.name.isdecimal():
                    continue
                try:
                    with open(e.path + "/comm") as f:
                        name = f.read(64).strip()
                except (OSError, UnicodeError):
                    continue
                category = GROUP.get(name)
                if name.endswith(".test") or name.startswith("vitest "):
                    category = "test"
                if category:
                    counts[category] += 1
    except OSError:
        return {}
    return counts


def counters(proc=Path("/proc")):
    result = {"t": time.monotonic(), "cores": {}, "disks": {}}
    try:
        for line in (proc / "stat").read_text().splitlines():
            if not line.startswith("cpu"):
                break
            key, *fields = line.split()
            if key[3:].isdecimal() and len(fields) >= 8:
                ticks = [int(x) for x in fields[:8]]
                result["cores"][key[3:]] = [sum(ticks), ticks[3] + ticks[4]]
    except (OSError, ValueError):
        result["cores"] = {}
    try:
        # Whole drives only. Summing partitions, device mapper or zram would double count.
        for line in (proc / "diskstats").read_text().splitlines():
            v = line.split()
            if len(v) >= 14 and re.fullmatch(
                r"nvme\d+n\d+|[shv]d[a-z]+|mmcblk\d+", v[2]
            ):
                result["disks"][v[2]] = [int(v[i]) for i in (3, 5, 6, 7, 9, 10, 12)]
    except (OSError, ValueError):
        result["disks"] = {}
    try:
        swap = dict(
            line.split()
            for line in (proc / "vmstat").read_text().splitlines()
            if line.startswith("pswp")
        )
        result["pages"] = int(swap["pswpin"]) + int(swap["pswpout"])
    except (OSError, KeyError, ValueError):
        pass
    return result


def delta(prev, cur):
    """Only use short intervals. Prolonged idle times and device resets break continuity."""
    elapsed = cur["t"] - prev.get("t", cur["t"])
    stats = {"core_busy_pct": {}, "io": {}, "swap_mib_s": None}
    if not 0.25 <= elapsed <= 30:
        return stats
    for core, (total, idle) in cur["cores"].items():
        old, wait = prev.get("cores", {}).get(core, (total, idle))
        if total > old and 0 <= idle - wait <= total - old:
            stats["core_busy_pct"][core] = round(
                100 * (1 - (idle - wait) / (total - old)), 1
            )
    if "pages" in cur and "pages" in prev and cur["pages"] >= prev["pages"]:
        stats["swap_mib_s"] = round(
            (cur["pages"] - prev["pages"])
            * os.sysconf("SC_PAGE_SIZE")
            / 2**20
            / elapsed,
            2,
        )
    for name, row in cur["disks"].items():
        before = prev.get("disks", {}).get(name)
        if before is None:
            continue
        diffs = [n - b for n, b in zip(row, before, strict=True)]
        if min(diffs) < 0:
            continue
        reads, rsec, rms, writes, wsec, wms, busy = diffs
        ops = reads + writes
        stats["io"][name] = {
            "read_mib_s": round(rsec / 2048 / elapsed, 2),
            "write_mib_s": round(wsec / 2048 / elapsed, 2),
            "await_ms": round((rms + wms) / ops, 2) if ops else None,
            "busy_pct": min(100, round(busy / (10 * elapsed), 1)),
        }
    return stats


def limit(host):
    """A maximum only. User policy, active lanes and affinity may reduce this further."""
    mem = host.get("memory_gib") or {}
    free = mem.get("MemAvailable")
    psi = host.get("psi10") or {}
    load = host.get("load")
    cores = host.get("host_cpus") or host.get("logical_cpus")
    if (
        free is None
        or load is None
        or not cores
        or any(
            not isinstance(v, (float, int)) or v < 0 or not math.isfinite(v)
            for v in (free, load, psi.get("memory"), psi.get("cpu"), psi.get("io"))
        )
    ):
        return 1
    shared = host.get("gpu_memory_gib") or {}
    swap = host.get("swap_mib_s") or 0
    busy = host.get("core_busy_pct", {})
    hot = sum(v >= 85 for v in busy.values())
    builds = host.get("build_processes", 0)
    io = list(host.get("io", {}).values())
    if (
        load >= cores * 0.8
        or free < 13
        or psi["memory"] > 2
        or psi["io"] > 12
        or psi["cpu"] > 50
        or builds >= 4
        or swap >= 64
        and psi["memory"] >= 0.5
        or shared.get("gtt_total")
        and shared.get("gtt_used", 0) > 0.88 * shared["gtt_total"]
        or hot >= cores * 0.85
        or any(d["busy_pct"] >= 90 and (d["await_ms"] or 0) >= 25 for d in io)
    ):
        return 1
    if (
        free < 20
        or builds
        or swap >= 16
        or hot >= cores * 0.65
        or psi["memory"] >= 1
        or psi["io"] >= 6
        or (host.get("gpu_busy_percent") or 0) > 90
        or any(d["busy_pct"] >= 70 and (d["await_ms"] or 0) >= 10 for d in io)
        or ("workloads" in host and not host["workloads"])
    ):
        return 2
    return 4


def adapt(host, previous, now):
    """Back off immediately. Retain each cut briefly without extending it on recovery."""
    current = limit(host)
    holds = {}
    for n in (1, 2):
        until = previous.get("holds", {}).get(str(n), 0)
        if current <= n:
            until = now + (12 if n == 1 else 20)
        if now < until <= now + 20:
            holds[str(n)] = until
    return {"adaptive_limit": min([current, *map(int, holds)]), "holds": holds}
