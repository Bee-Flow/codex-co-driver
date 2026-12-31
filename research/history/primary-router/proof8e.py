"""Trusted synthetic host. A predeclared sidecar needs independent byte evidence."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path

import contracts8
import routeplan
import verification
from integration import gate


@dataclass(frozen=True)
class Output:
    package: str
    name: str
    expected: str

    def digest(self, data):
        return routeplan.fingerprint([self.package, self.name, data.hex()])

    def checker(self):
        return routeplan.fingerprint(["flat-output-1", self.name, self.package])

    def pin(self):
        if (
            not self.package.startswith("lead:output:")
            or not contracts8.safe(self.name)
            or "/" in self.name
            or not self.expected
            or len(self.expected.encode()) > 65536
        ):
            raise ValueError("invalid output")
        return self.checker(), self.digest(self.expected.encode())

    def observe(self, db, job, graph, binding, root, session, base, actor):
        root = Path(root).resolve(strict=True)
        changed, rev = gate.revision(root, session, base)
        self.pin()
        if self.name not in changed:
            raise ValueError("unobserved output")
        with os.fdopen(
            os.open(root / self.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as stream:
            meta = os.fstat(stream.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise ValueError("unknown source")
            observed = self.digest(stream.read(65537))
        if gate.revision(root, session, base)[1] != rev:
            raise ValueError("revision changed")
        verification.host_result(
            db, job, graph, binding, rev, self.package, actor, self.checker(), observed
        )
