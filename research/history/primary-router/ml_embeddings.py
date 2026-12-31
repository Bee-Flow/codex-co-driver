"""One-CPU GGUF comparison. Synthetic fixtures only, no Ollama service or network."""

import json
import os
import resource
import subprocess
import time
from tempfile import TemporaryDirectory

import numpy as np

from semantic.accelerators import BASE, MODELS, corpus, resolve


def measure(name, directory):
    path, digest = resolve(name)
    rows = [
        line.split("\t") for line in (BASE / "validation.tsv").read_text().splitlines()
    ]
    labels, _, texts = corpus(name, [row[2] for row in rows])
    env = {
        "HOME": directory,
        "PATH": "/usr/bin",
        "XDG_CACHE_HOME": directory,
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.monotonic()
    proc = subprocess.run(
        [
            "/usr/bin/llama-embedding",
            "--offline",
            "--no-warmup",
            "--log-colors",
            "off",
            "-lv",
            "4",
            "-m",
            path,
            "-t",
            "1",
            "-tb",
            "1",
            "-c",
            "512",
            "-b",
            "512",
            "-ub",
            "512",
            "--device",
            "none",
            "-ngl",
            "0",
            "--no-op-offload",
            "--embd-output-format",
            "array",
            "--embd-separator",
            "<#sep#>",
            "-p",
            "<#sep#>".join(texts),
        ],
        env=env,
        capture_output=True,
        timeout=180,
        check=True,
    )
    wall = time.monotonic() - start
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    vectors = np.array(json.loads(proc.stdout))
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if (
        len(vectors) != len(texts)
        or not np.isfinite(vectors).all()
        or np.min(norms) < 1e-6
    ):
        raise ValueError("Invalid local vectors")
    vectors /= norms
    n = len(labels)
    ranks = np.argmax(vectors[n:] @ vectors[:n].T, axis=1)
    return {
        "sha256": digest[7:],
        "seeds": n,
        "queries": len(rows),
        "correct": sum(labels[i] == row[0] for i, row in zip(ranks, rows, strict=True)),
        "wall_s": wall,
        "cpu_s": after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime,
    }


if __name__ == "__main__":
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    with TemporaryDirectory() as tmp:
        print(json.dumps({name: measure(name, tmp) for name in MODELS}, indent=2))
