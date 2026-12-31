"""Portable offline regression checks for the two release launchers."""

import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CURRENT = ROOT / "cli" / "codex-codriver-8z5.py"
REFERENCE = ROOT / "cli" / "codex-codriver-8z4.py"
FIXTURE = Path(__file__).with_name("fixture_codex.py")
EXPECTED_REFERENCE = "347ec4ebc1557c1eb9c6ab985b4db53b786dc2ca9519cf677c78c06417e28708"


class PortableCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="codriver-public-check-")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.env = {
            "HOME": str(self.home), "CODEX_HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.home), "LANG": "C.UTF-8", "PYTHONUTF8": "1",
            "PATH": str(self.home),
        }

    def invoke(self, script, *args, input=None, expected=0):
        result = subprocess.run(
            [sys.executable, "-IB", str(script), *args],
            cwd=self.home, env=self.env, input=input or "", timeout=30,
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def use_fixture(self):
        target = self.home / "codex"
        target.write_text(
            "#!/bin/sh\nexec " + shlex.quote(sys.executable) + " -IB " +
            shlex.quote(str(FIXTURE)) + ' "$@"\n', encoding="utf-8",
        )
        target.chmod(0o700)

    def test_planner_and_preview_need_no_codex_executable(self):
        result = self.invoke(CURRENT, "--check-routing")
        self.assertIn("18/18 planning checks", result.stdout)
        for script, version in ((CURRENT, "8Z.5"), (REFERENCE, "8Z.4")):
            with self.subTest(version=version):
                self.assertIn(version, self.invoke(script, "--version").stdout)
                preview = self.invoke(script, "--demo").stdout
                self.assertIn("Luna", preview)
                self.assertIn("Sol", preview)

    def test_reference_hash_and_synthetic_lookup(self):
        current = runpy.run_path(str(CURRENT))
        reference = runpy.run_path(str(REFERENCE))
        self.assertEqual(current["OLDHASH"], EXPECTED_REFERENCE)
        self.assertEqual(current["digest"](REFERENCE), EXPECTED_REFERENCE)
        self.assertEqual(current["CACHE"], reference["CACHE"])
        self.assertEqual(len(current["CACHE"]), 298)

    def test_stdio_assessment_is_read_only(self):
        for script in (CURRENT, REFERENCE):
            with self.subTest(script=script.name):
                example = runpy.run_path(str(script))["example"]()
                messages = (
                    {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                    {"id": 2, "method": "tools/list"},
                    {"id": 3, "method": "tools/call", "params": {"name": "assess", "arguments": example}},
                )
                result = self.invoke(script, "--mcp", input="\n".join(map(json.dumps, messages)) + "\n")
                _, tools, reply = map(json.loads, result.stdout.splitlines())
                self.assertTrue(tools["result"]["tools"][0]["annotations"]["readOnlyHint"])
                answer = json.loads(reply["result"]["content"][0]["text"])
                self.assertIs(answer["can_write"], False)

    @unittest.skipUnless(os.name == "posix", "The Codex launcher and fixture require POSIX.")
    def test_compare_uses_both_packaged_launchers_with_the_offline_fixture(self):
        self.use_fixture()
        for case in ("count", "orbit"):
            with self.subTest(case=case):
                result = self.invoke(CURRENT, "--compare", case)
                self.assertIn("8Z.4", result.stdout)
                self.assertIn("8Z.5", result.stdout)
                self.assertIn("Equal success not established", result.stdout)
                self.assertEqual(result.stdout.count("Fixture answer."), 2)

    def test_compare_rejects_modified_reference_before_starting_codex(self):
        current = Path(shutil.copy2(CURRENT, self.home))
        reference = Path(shutil.copy2(REFERENCE, self.home))
        with reference.open("ab") as stream:
            stream.write(b"\n")
        result = self.invoke(current, "--compare", "count", expected=1)
        self.assertIn("Need a verified 8Z.4 backup", result.stderr)
        self.assertIn("Nothing sent", result.stderr)

    def test_missing_usage_remains_unknown(self):
        current = runpy.run_path(str(CURRENT))
        old = {"inputTokens": 1_000, "cachedInputTokens": 900, "outputTokens": 10,
               "totalTokens": 1_010, "reasoningOutputTokens": 0}
        new = {"inputTokens": 2_000, "cachedInputTokens": 1_000, "outputTokens": 50,
               "totalTokens": 2_050, "reasoningOutputTokens": 0}
        diff = current["difference"](new, old)
        self.assertEqual(diff["inputTokens"], 1_000)
        self.assertEqual(diff["cachedInputTokens"], 100)
        self.assertIsNone(current["difference"](new, None))
        self.assertTrue(current["combine"]([None, diff])["partial"])


if __name__ == "__main__":
    unittest.main()
