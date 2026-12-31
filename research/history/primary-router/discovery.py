"""Read the supported Codex stdio catalog and intersect it with local T3 preferences."""

import json
import os
import selectors
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path.home()
T3 = HOME / ".t3/userdata"
LAUNCHER = HERE.parent / "codex-t3"
STATE = HOME / ".local/state/t3-router"


def provider_env():
    env = os.environ.copy()
    for key in (
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "OPENAI_API_BASE",
        "OPENAI_BASE_URL",
        "OPENAI_ORG_ID",
        "OPENAI_PROJECT_ID",
        "T3CODE_SERVER_URL",
        "CODEX_HOME",
        "T3CODE_HOME",
    ):
        env.pop(key, None)
    return env


def read(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return default


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


@contextmanager
def app():
    """Only make metadata requests. Never forward provider messages or account data."""
    with subprocess.Popen(
        [LAUNCHER, "app-server"],
        cwd=HERE,
        env=provider_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    ) as proc:
        incoming = proc.stdout
        outgoing = proc.stdin
        if incoming is None or outgoing is None:
            raise RuntimeError("Codex did not open its metadata pipes.")
        counter = 0
        pending = bytearray()

        def request(method, params=None):
            nonlocal counter
            counter += 1
            message = {"method": method}
            if params is not None:
                message.update(id=counter, params=params)
            outgoing.write(json.dumps(message).encode() + b"\n")
            if params is None:
                return
            deadline = time.monotonic() + 12
            with selectors.DefaultSelector() as selector:
                selector.register(incoming, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if b"\n" not in pending:
                        if not selector.select(max(0, deadline - time.monotonic())):
                            break
                        chunk = os.read(incoming.fileno(), 65536)
                        if not chunk:
                            break
                        pending.extend(chunk)
                        continue
                    line, _, rest = pending.partition(b"\n")
                    pending[:] = rest
                    response = json.loads(line)
                    if response.get("id") == counter:
                        if "error" in response:
                            raise RuntimeError(f"Codex rejected {method}")
                        return response["result"]
            raise TimeoutError(method)

        try:
            request(
                "initialize",
                {
                    "clientInfo": {"name": "local_t3_router", "version": "1.0"},
                    "capabilities": {"experimentalApi": True},
                },
            )
            request("initialized")
            yield request
        finally:
            outgoing.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


def discover():
    page = {"includeHidden": False, "limit": 100}
    models = []
    with app() as request:
        while True:
            result = request("model/list", page)
            for entry in result["data"]:
                if entry["hidden"]:
                    continue
                models.append(
                    {
                        "id": entry["model"],
                        "efforts": [
                            e["reasoningEffort"]
                            for e in entry["supportedReasoningEfforts"]
                        ],
                        "speeds": entry.get("additionalSpeedTiers", []),
                        "service_ids": [s["id"] for s in entry.get("serviceTiers", [])],
                        "multi_agent": entry.get("multiAgentVersion"),
                        "input_modalities": entry.get("inputModalities", []),
                        "service_default": entry.get("defaultServiceTier"),
                        "codex_default": entry.get("isDefault", False),
                        "default_effort": entry["defaultReasoningEffort"],
                    }
                )
            if not result.get("nextCursor"):
                break
            page["cursor"] = result["nextCursor"]
        try:
            modes = [
                m["mode"]
                for m in request("collaborationMode/list", {})["data"]
                if isinstance(m.get("mode"), str)
            ]
        except (RuntimeError, KeyError, TypeError):
            modes = []
    if not models:
        raise RuntimeError("Empty Codex catalog")
    return {"fetched": int(time.time()), "models": models, "collaboration_modes": modes}


def hook_status():
    with app() as request:
        raw = request("hooks/list", {"cwds": [str(HERE)]})
    return {
        h["eventName"]: h["trustStatus"] if h["enabled"] else "disabled"
        for row in raw["data"]
        for h in row["hooks"]
        if h["source"] == "sessionFlags"
        and str(LAUNCHER.parent / "gate.py") in h.get("command", "")
    }


def cached(name, loader, ttl, force=False):
    """Refresh at most once per TTL, under a cross-process lock. Keep last good data."""
    import fcntl

    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = STATE / f"{name}.json"
    old = read(path, {})
    if not force and time.time() - old.get("fetched", 0) < ttl:
        return old
    with (STATE / f"{name}.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if old and not force:
                return old
            raise RuntimeError("Discovery refresh is busy") from None
        old = read(path, {})
        if not force and time.time() - old.get("fetched", 0) < ttl:
            return old
        if (
            not force
            and time.time() - os.fstat(lock.fileno()).st_mtime < 60
            and os.fstat(lock.fileno()).st_size
        ):
            return old
        lock.seek(0)
        lock.truncate()
        lock.write("refresh\n")
        lock.flush()
        try:
            result = loader()
            save(path, result)
            lock.seek(0)
            lock.truncate()
            return result
        except (
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            OSError,
            subprocess.SubprocessError,
        ):
            if force or not old:
                raise
            return old


def catalog(refresh=False, offline=False):
    result = (
        read(STATE / "models.json", {})
        if offline
        else cached("models", discover, 6 * 3600, refresh)
    )
    manifest = read(T3 / "model-manifest.json", {}).get("manifest", {})
    states = {
        m["slug"]: m["status"]
        for m in manifest.get("providers", {}).get("codex", {}).get("models", [])
    }
    settings = read(T3 / "settings.json", {})
    hidden = (
        settings.get("providerModelPreferences", {})
        .get("codex", {})
        .get("hiddenModels", [])
    )
    data = {}
    for model in result.get("models", []):
        name = model["id"]
        state = states.get(name, "unconfirmed")
        data[name] = dict(model, t3=state, hidden=name in hidden)
    return {
        "fetched": result.get("fetched", 0),
        "models": data,
        "collaboration_modes": result.get("collaboration_modes", []),
        "t3_only": sorted(
            set(manifest.get("currentModels", {}).get("codex", [])) - data.keys()
        ),
        "default": settings.get("defaultModelSelection", {}).get("model"),
        "runtime": settings.get("defaultRuntimeMode"),
        "default_options": {
            item["id"]: item["value"]
            for item in settings.get("defaultModelSelection", {}).get("options", [])
            if item.get("id") in ("serviceTier", "reasoningEffort")
        },
    }


def _t3_limits():
    proc = subprocess.run(
        [HOME / ".local/bin/t3", "usage", "limits", "--base-dir", T3.parent],
        env=provider_env(),
        capture_output=True,
        timeout=6,
        check=True,
    )
    from datetime import datetime

    current = []
    for account in json.loads(proc.stdout).get("accounts", []):
        if account.get("driver") != "codex":
            continue
        data = account.get("limits") or {}
        for window in data.get("windows", []):
            percent = window.get("remainingPercent")
            if isinstance(percent, (float, int)) and 0 <= percent <= 100:
                current.append(
                    {
                        "remaining_percent": percent,
                        "minutes": window.get("windowDurationMins"),
                        "checked": datetime.fromisoformat(
                            data["checkedAt"]
                        ).timestamp(),
                        "reset": datetime.fromisoformat(window["resetsAt"]).timestamp(),
                    }
                )
    return current


def limits():
    """Prefer T3's fresh subscription data. Desktop can be closed during CLI work."""
    now = int(time.time())
    try:
        recent = [
            item
            for item in _t3_limits()
            if item["reset"] > now and 0 <= now - item["checked"] < 3600
        ]
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        recent = []
    if recent:
        return {"fetched": now, "windows": recent, "source": "t3"}
    # This is a metadata request to the existing ChatGPT-only CLI. It starts no
    # thread or turn. Keep neither account identifiers nor any credit details.
    with app() as request:
        result = request("account/rateLimits/read", {})
    return parse_limits(result["rateLimits"] or {}, now)


def parse_limits(limits, now):
    windows = []
    for label in ("primary", "secondary"):
        window = limits.get(label)
        if not isinstance(window, dict):
            continue
        used = window.get("usedPercent")
        reset = window.get("resetsAt")
        minutes = window.get("windowDurationMins")
        if (
            type(used) not in (int, float)
            or not 0 <= used <= 100
            or type(reset) is not int
            or reset <= now
        ):
            continue
        windows.append(
            {
                "remaining_percent": 100 - used,
                "minutes": minutes if type(minutes) is int else None,
                "checked": now,
                "reset": reset,
            }
        )
    return {"fetched": now, "windows": windows, "source": "codex"}


def observe_quota(event):
    """Reuse the existing App Server stream. Keep only the two primary numeric windows."""
    import fcntl

    if event.get("method") != "account/rateLimits/updated":
        return
    limits = event["params"]["rateLimits"]
    if limits.get("limitId") not in (None, "codex"):
        return
    now = int(time.time())
    snapshot = parse_limits(limits, now)
    if not snapshot["windows"]:
        return
    path = STATE / "quota.json"
    with (STATE / "quota.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old = read(path, {})

        def band(windows):
            val = min((w["remaining_percent"] for w in windows), default=100)
            return val <= 0, val <= 10

        if now - old.get("fetched", 0) < 60 and band(old.get("windows", ())) == band(
            snapshot["windows"]
        ):
            return
        save(path, snapshot)


def quota(offline=False):
    try:
        if offline:
            data = read(STATE / "quota.json", {})
        else:
            data = cached("quota", limits, 600)
        return [
            w
            for w in data.get("windows", [])
            if w["reset"] > time.time() and time.time() - w["checked"] < 3600
        ]
    except (
        RuntimeError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ):
        return []
