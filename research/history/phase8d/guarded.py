"""Entry point for Studio's relative native_runtime.py, in a private cwd."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.environ.get("CO_DRIVER_STUDIO", "."))))
import native_runtime as runtime
from native_stack import ROOT, Stack


def empty(project):
    for args in (["ps", "-aq"], ["volume", "ls", "-q"], ["network", "ls", "-q"]):
        if subprocess.check_output(
            [
                "docker",
                *args,
                "--filter",
                "label=com.docker.compose.project=" + project,
            ],
            timeout=20,
        ).strip():
            return False
    return True


class Guarded(Stack):
    def render(self):
        super().render()
        spec = json.loads(self.file.read_text())
        assert (
            list(spec["networks"]) == ["default"]
            and spec["networks"]["default"]["internal"] is True
        )
        assert all(not v for v in spec["volumes"].values())
        init = self.root / "init"
        shutil.copytree(ROOT / "core/docker/mysql-init", init)
        init.chmod(0o755)
        for file in init.iterdir():
            assert file.suffix == ".sql" and file.is_file()
            file.chmod(0o644)
        for name, s in spec["services"].items():
            assert not any(
                s.get(k)
                for k in (
                    "ports",
                    "privileged",
                    "network_mode",
                    "networks",
                    "devices",
                    "pid",
                    "ipc",
                    "volumes_from",
                    "container_name",
                    "build",
                    "cap_add",
                )
            )
            s.update(
                mem_limit="2g" if name in ("mysql", "mattermost") else "1g",
                cpuset="4-7",
                pull_policy="never",
            )
            for i, mount in enumerate(s.get("volumes", [])):
                src, dest, *opts = mount.split(":")
                if src in spec["volumes"]:
                    continue
                if src == str(ROOT / "core/docker/mysql-init"):
                    src = str(init)
                    s["volumes"][i] = src + ":" + dest + ":ro"
                assert (
                    opts == ["ro"]
                    and Path(src).resolve().is_relative_to(self.root.resolve())
                    and "docker.sock" not in mount
                )
        self.file.write_text(json.dumps(spec))

    def compose(self, *args, **kw):
        result = super().compose(*args, **kw)
        if args[0] == "up":
            ids = super().compose("ps", "-aq").split()
            assert ids
            audit = []
            for item in json.loads(
                subprocess.check_output(["docker", "inspect", *ids], timeout=30)
            ):
                host = item["HostConfig"]
                assert (
                    not host["Privileged"]
                    and not host["PortBindings"]
                    and host["Memory"] > 0
                )
                assert host["CpusetCpus"] == "4-7"
                for m in item["Mounts"]:
                    if m["Type"] == "bind":
                        assert not m["RW"] and Path(
                            m["Source"]
                        ).resolve().is_relative_to(self.root.resolve())
                assert host["NetworkMode"] == self.project + "_default"
                audit.append(
                    {
                        "service": item["Config"]["Labels"]["com.docker.compose.service"],
                        "image": item["Image"],
                        "state": item["State"]["Status"],
                        "memory": host["Memory"],
                        "cores": host["CpusetCpus"],
                    }
                )
            assert (
                subprocess.check_output(
                    [
                        "docker",
                        "network",
                        "inspect",
                        self.project + "_default",
                        "--format",
                        "{{.Internal}}",
                    ],
                    text=True,
                    timeout=15,
                ).strip()
                == "true"
            )
            with open(self.project + ".jsonl", "a") as out:
                print(json.dumps(audit), file=out)
        return result

    def start(self):
        assert empty(self.project)
        with open("owned", "x") as f:
            f.write(self.project)
        super().start()

    def close(self):
        if Path("owned").exists() and Path("owned").read_text() == self.project:
            super().close()
            assert empty(self.project)
            Path("owned").rename(self.project + ".closed")


if __name__ == "__main__":
    assert __debug__
    runtime.Stack = Guarded
    runtime.main()
