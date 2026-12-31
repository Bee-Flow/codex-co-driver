import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.resolve()))
from adapter import attempt, commit, decide, freeze, grade, revision
from docker_trial import prepare
from pilot import STUDIO
from receipts import total

sys.path.insert(0, str(STUDIO))
import native_runtime as runtime


class Tests(unittest.TestCase):
    def setUp(self):
        self.d = root / self._testMethodName
        self.d.mkdir()
        self.base = revision(self.d, None)

    def deliver(self, role="lead", value="ok"):
        # Each test has a separate parent directory for its durable claim.
        folder = self.d / "src"
        folder.mkdir(exist_ok=True)
        return commit(folder, {"result": value}, ["result"], role, self.base)

    def test_worker_exit(self):
        r = subprocess.run(
            [sys.executable, "-IB", "-c", "raise SystemExit(7)"], check=False
        )
        self.assertEqual(r.returncode, 7)
        self.assertFalse((self.d / "claim").exists())
        self.assertTrue(self.deliver())
        self.assertFalse(self.deliver())

    def test_timeout_after_write(self):
        self.assertTrue(self.deliver())
        file = self.d / "src/result"
        before = file.stat().st_mtime_ns
        with self.assertRaises(subprocess.TimeoutExpired):
            subprocess.run(
                [sys.executable, "-IB", "-c", "import time;time.sleep(3)"],
                timeout=0.1,
                check=True,
            )
        self.assertFalse(self.deliver())
        self.assertEqual(file.stat().st_mtime_ns, before)

    def test_duplicate(self):
        self.assertTrue(self.deliver())
        self.assertFalse(self.deliver())
        with self.assertRaises(RuntimeError):
            self.deliver(value="different")
        with self.assertRaises(PermissionError):
            self.deliver(role="helper")
        self.assertEqual((self.d / "src/result").read_text(), "ok")

    def test_missing(self):
        key = ["t", "a", self.base]
        for review in (None, "REVIEW_OK", [key, "lead", "approved"]):
            self.assertFalse(
                grade(key, True, True, [key, "host", "pass"], review)["verified"]
            )
        self.assertFalse(grade(key, True, True)["verified"])

    def test_revision(self):
        key = ["t", "a", self.base]
        review = [key, "checker", "approved"]
        self.assertTrue(
            grade(key, True, True, [key, "host", "pass"], review)["verified"]
        )
        (self.d / "late").write_text("new")
        for changed in (
            ["t", "a", revision(self.d, None)],
            ["t", "b", self.base],
            ["u", "a", self.base],
        ):
            self.assertFalse(
                grade(changed, True, True, [changed, "host", "pass"], review)[
                    "verified"
                ]
            )

    def test_dispatch(self):
        p = {"write": True, "start": [{}], "after": [{"role": "reviewer"}]}
        self.assertEqual(decide("D", "ui", 1, p)["readers"], 1)
        self.assertIsNone(decide("D", "py", 0, p)["writer"])
        self.assertEqual(decide("D", "ts", 1, p)["engine"], "safe hold")

    def test_cost(self):
        meta = {
            "task": "one",
            "attempt": "failed",
            "role": "lead",
            "model": "gpt-6.2-sol",
            "effort": "medium",
            "tier": "standard",
        }
        inventory = {"x": meta, "y": dict(meta, attempt="retry", role="reviewer")}
        x = dict(
            meta,
            id="x",
            kind="terminal",
            inputTokens=20,
            cachedInputTokens=10,
            outputTokens=5,
            reasoningOutputTokens=3,
            ms=22,
            card="codex-pro-2026-12-30.1",
        )
        y = dict(x, **inventory["y"], id="y")

        def price(events, passed=("one",)):
            return total(inventory, events, passed, "2026-12-30")

        self.assertEqual(price([x, x, y, {"kind": "aggregate"}]), 3550000)
        for events in (
            [x],
            [x, y, dict(x, ms=23)],
            [x, dict(y, cachedInputTokens=21)],
            [x, dict(y, reasoningOutputTokens=None)],
        ):
            self.assertIsNone(price(events))
        self.assertIsNone(price([x, y], []))

    def test_peer(self):
        prepare(self.d)
        reports = []
        for jobs in json.loads((self.d / "jobs.json").read_text()):
            names = [j["name"] for j in jobs]
            posts = []
            team = SimpleNamespace(
                names=names,
                stack=SimpleNamespace(root=self.d),
                api=lambda *a: [],
                post=lambda *a, posts=posts: posts.append(a) or "posted",
            )
            config = {"readonly": True, "profiles": jobs}
            with patch.object(runtime, "listen"), patch.object(runtime, "emit"):
                for job in jobs:
                    name = job["name"]
                    peer = runtime.Peer(team, name, None, config, workspace=object())
                    peer.running = True

                    def call(tool, peer=peer, **args):
                        return peer.mcp(
                            {
                                "method": "tools/call",
                                "params": {"name": tool, "arguments": args},
                            }
                        )

                    tools = {
                        t["name"] for t in peer.mcp({"method": "tools/list"})["tools"]
                    }
                    denied = ["publish", "merge", "request_launch", "review_copy"]
                    for tool in denied:
                        self.assertNotIn(tool, tools)
                        self.assertEqual(
                            call(tool)["content"][0]["text"], "Not available"
                        )
                    status = json.loads(
                        call("team_status", profiles=True)["content"][0]["text"]
                    )
                    self.assertEqual(status["peers"], names)
                    self.assertFalse(call("message", text=name).get("isError"))
                    reports.append(
                        {
                            "name": name,
                            "count": len(names),
                            "denied": denied,
                            "action": "team_status + message",
                        }
                    )
            self.assertEqual([x[0] for x in posts], names)
        (self.d / "peer.json").write_text(json.dumps(reports, indent=2))


if __name__ == "__main__":
    assert __debug__
    freeze()
    root = attempt("tests")
    print(root.name, flush=True)
    with (root / "tests.log").open("w") as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
        )
    print((root / "tests.log").read_text())
    sys.exit(not result.wasSuccessful())
