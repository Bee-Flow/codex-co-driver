"""Lossless compact compilation. The same row layout is used for individual inference."""

import re, json, os, time, sys, random, functools
import numpy as np
from pathlib import Path
from bank import CATEGORIES, render
from intent_model import LIMIT, encode, tokenizer


def compiler(data, tok):
    @functools.lru_cache(maxsize=50000)
    def sub(t):
        return tok.encode(t, add_special_tokens=False).ids

    def compile_side(r):
        first = "Previous user: " + r[0] + "\nObserved: " + r[1]
        second = "User now: " + r[2]

        def parts(text):
            return [
                (-1 if s == "{task}" else -2 if s == "{item}" else sub(s))
                for s in re.split(r"(\{task\}|\{item\})", text)
                if s
            ]

        return [[101]] + parts(first) + [[102]] + parts(second) + [[102]]

    T = [(sub(t[1]), sub(t[2])) for t in data["tasks"]]
    F = [(compile_side(f[1:4]), compile_side(f[4:])) for f in data["frames"]]
    return T, F


def expand(parts, task):
    z = []
    for p in parts:
        if p == -1:
            z.extend(task[0])
        elif p == -2:
            z.extend(task[1])
        else:
            z.extend(p)
    return z


def lengths(parts, tasks):
    return (
        sum(len(x) for x in parts if isinstance(x, list))
        + parts.count(-1) * tasks[:, 0]
        + parts.count(-2) * tasks[:, 1]
    )


def inspect(data, tok):
    tasks, frames = compiler(data, tok)
    lengths_t = np.asarray([[len(x) for x in row] for row in tasks])
    lens = np.stack(
        [np.maximum(lengths(p, lengths_t), lengths(n, lengths_t)) for p, n in frames]
    )
    rng = random.Random(844)
    for i, (p, n) in enumerate(frames):
        j = rng.randrange(len(tasks))
        rendered = render(data["frames"][i], data["tasks"][j])
        for a, b in [(p, rendered[:3]), (n, rendered[3:])]:
            seq = expand(a, tasks[j])
            if len(seq) <= LIMIT:
                assert seq == encode(tok, b), ("tokenization mismatch", i, j)
    return tasks, frames, lens


def arrays(data, tok):
    tasks, frames, lens = inspect(data, tok)
    n, m = lens.shape
    peak = int(lens.max())
    assert peak <= LIMIT, peak
    ids = np.zeros((n * m, 2, peak), dtype=np.int16)
    labels = np.repeat(
        np.asarray([CATEGORIES.index(f[0]) for f in data["frames"]], dtype=np.int64), m
    )
    for i, fr in enumerate(frames):
        for j, t in enumerate(tasks):
            for h in range(2):
                row = expand(fr[h], t)
                ids[i * m + j, h, : len(row)] = row
    return ids, labels, lens.reshape(-1)


if __name__ == "__main__":
    tok = tokenizer(sys.argv[1])
    for name, data in json.load(open(sys.argv[2])).items():
        tasks, frames, lens = inspect(data, tok)
        print(
            name,
            len(tasks),
            len(frames),
            lens.min(),
            lens.mean(),
            lens.max(),
            int((lens > LIMIT).sum()),
        )
