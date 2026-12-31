"""Verify the bundled 8S–8Y models and optionally restore split checkpoints."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models"


def safe_path(name):
    path = ROOT / name
    if not path.resolve().is_relative_to(MODEL_DIR.resolve()) or path.is_symlink():
        raise ValueError(f"Unexpected model path: {name}")
    return path


def verify(inputs, item, output=None):
    digest = hashlib.sha256()
    size = 0
    for part in inputs:
        with part.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 512), b""):
                digest.update(chunk)
                size += len(chunk)
                if output is not None:
                    output.write(chunk)
    if size != item["bytes"] or digest.hexdigest() != item["sha256"]:
        raise ValueError(f"Size or SHA-256 mismatch: {item['path']}")


def process(item, restore):
    target = safe_path(item["path"])
    if "parts" not in item:
        verify([target], item)
        return
    parts = [safe_path(part) for part in item["parts"]]
    if target.exists() or not restore:
        verify(parts, item)
        if target.exists():
            verify([target], item)
        return
    # Link only a fully verified file. The link fails if another writer got there first.
    with tempfile.NamedTemporaryFile(dir=target.parent) as temp:
        verify(parts, item, temp)
        temp.flush()
        os.link(temp.name, target)
    print(f"Restored {item['path']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["verify", "restore"], nargs="?", default="verify")
    options = parser.parse_args()
    entries = json.loads((MODEL_DIR / "manifest.json").read_bytes())
    unique = {}
    for item in entries:
        previous = unique.setdefault(item["path"], item)
        for key in ("bytes", "sha256", "parts"):
            if previous.get(key) != item.get(key):
                raise ValueError(f"Inconsistent references to {item['path']}")
    if not unique:
        raise ValueError("Empty manifest")
    for item in unique.values():
        process(item, options.command == "restore")
    print(f"Verified {len(unique)} unique 8S–8Y artifacts ({len(entries)} references).")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        raise SystemExit(f"Model verification failed: {exc}") from exc
