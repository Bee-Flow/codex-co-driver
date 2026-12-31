"""Read-only cgroup v2 samples for the named private trial."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

root = Path(sys.argv[1]).resolve()
assert root.parent == Path(__file__).resolve().parent and root.name.startswith(
    "native-"
)
with (root / "samples.jsonl").open("x") as out:
    for _ in range(1500):
        if len(list(root.glob("*/*.closed"))) >= 10 or (root / "done").exists():
            break
        for marker in root.glob("*/owned"):
            try:
                name = marker.read_text()
                if not re.fullmatch("astudio[a-f0-9]{12}", name):
                    continue
                fmt = '{{.ID}} {{.Label "com.docker.compose.service"}}'
                raw = subprocess.check_output(
                    [
                        "docker",
                        "ps",
                        "--no-trunc",
                        "--filter",
                        "label=com.docker.compose.project=" + name,
                        "--format",
                        fmt,
                    ],
                    timeout=5,
                    text=True,
                )
                for line in raw.splitlines():
                    cid, service = line.split()
                    path = Path("/sys/fs/cgroup/system.slice") / (
                        "docker-" + cid + ".scope"
                    )
                    cpu = int((path / "cpu.stat").read_text().split()[1])
                    peak = int((path / "memory.peak").read_text())
                    current = int((path / "memory.current").read_text())
                    print(
                        json.dumps([time.time(), name, service, cpu, peak, current]),
                        file=out,
                        flush=True,
                    )
            except (FileNotFoundError, ProcessLookupError):
                continue
        time.sleep(2)
