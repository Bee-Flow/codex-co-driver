"""Local-only release checks. No machine-learning packages or accounts needed."""

import csv
from hashlib import sha256
import json
from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class WeightTests(unittest.TestCase):
    def test_all_8s_to_8y_references(self):
        tools = runpy.run_path(str(ROOT / "tools/models.py"))
        entries = json.loads((ROOT / "models/manifest.json").read_bytes())
        self.assertEqual(len(entries), 23)
        self.assertEqual(len({entry["path"] for entry in entries}), 16)
        for entry in entries:
            with self.subTest(path=entry["path"]):
                tools["process"](entry, False)

    def test_corruption_and_existing_output(self):
        process = runpy.run_path(str(ROOT / "tools/models.py"))["process"]
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            process.__globals__.update(ROOT=folder, MODEL_DIR=folder)
            first, second = folder / "a", folder / "b"
            target = folder / "model"
            item = {"path": "model", "parts": ["a", "b"], "bytes": 4,
                    "sha256": sha256(b"abcd").hexdigest()}
            first.write_bytes(b"ab")
            second.write_bytes(b"cx")
            with self.assertRaises(ValueError):
                process(item, True)
            self.assertFalse(target.exists())
            second.write_bytes(b"cd")
            process(item, True)
            process(item, True)
            self.assertEqual(target.read_bytes(), b"abcd")
            target.write_bytes(b"mine")
            with self.assertRaises(ValueError):
                process(item, True)
            self.assertEqual(target.read_bytes(), b"mine")

    def test_8j_delta(self):
        folder = ROOT / "research/early/8j/tuned-delta"
        info = json.loads((folder / "manifest.json").read_bytes())
        self.assertEqual(len(info["parts"]), 8)
        self.assertEqual(digest(folder / "tuned.header"), info["tuned_header_sha256"])
        for part in info["parts"]:
            with self.subTest(part=part["name"]):
                self.assertEqual(digest(folder / part["name"]), part["sha256"])

    def test_archive_provenance(self):
        for subdir in ("early", "history"):
            root = ROOT / "research" / subdir
            with (root / "PROVENANCE.tsv").open(encoding="utf-8") as file:
                rows = list(csv.DictReader(file, delimiter="\t"))
            self.assertTrue(rows)
            for row in rows:
                with self.subTest(file=row["file"]):
                    self.assertEqual(digest(root / row["file"]),
                                     row.get("staged_sha256") or row["sha256"])
