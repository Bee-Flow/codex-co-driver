"""Lossless factorized training data. A pair supplies two independent inputs."""

import functools, re, json, random
import numpy as np
import intent_model as im

SLOT = re.compile(r"(\{[a-z]+\})")


def format_example(mode, row):
    if mode == "rank":
        query, passage = row
        return query, passage
    h, e, c = row
    return "Previous user: " + h + "\nObserved: " + e, "User now: " + c


def encode(tok, mode, row):
    z = tok.encode(*format_example(mode, row)).ids
    if len(z) > im.LIMIT or z[0] != 101 or z.count(102) != 2:
        raise ValueError("record exceeds supported bounds")
    return z


def compile_blocks(tok, mode, data):
    @functools.lru_cache(maxsize=60000)
    def sub(v):
        return tok.encode(v, add_special_tokens=False).ids

    for block in data:
        keys = block["slots"]
        names = {"{" + s + "}": -i - 1 for i, s in enumerate(keys)}
        tasks = [[sub(x) for x in t] for t in block["tasks"]]

        def compile_one(entry):
            a, b = format_example(mode, entry)

            def seq(text):
                return [
                    names[x] if x in names else sub(x) for x in SLOT.split(text) if x
                ]

            return [[101]] + seq(a) + [[102]] + seq(b) + [[102]]

        frames = [
            (compile_one(p), compile_one(n), kind) for p, n, kind in block["frames"]
        ]
        yield block, tasks, frames


def expand(parts, task):
    z = []
    for p in parts:
        z.extend(task[-p - 1] if isinstance(p, int) else p)
    return z


def lens(parts, lengths):
    return sum(len(x) for x in parts if isinstance(x, list)) + sum(
        (lengths[:, -p - 1] for p in parts if isinstance(p, int)),
        np.zeros(len(lengths), dtype=np.int16),
    )


def compile_all(tok, mode, data, measure=False):
    stages = []
    count = 0
    peak = 0
    rng = random.Random(8220)
    for block, tasks, frames in compile_blocks(tok, mode, data):
        ls = np.asarray([[len(x) for x in t] for t in tasks])
        lengths = np.stack([np.maximum(lens(a, ls), lens(b, ls)) for a, b, _ in frames])
        assert int(lengths.max()) <= im.LIMIT, (block["name"], int(lengths.max()))
        for i, (a, b, _) in enumerate(frames):
            j = rng.randrange(len(tasks))
            labels = dict(zip(block["slots"], block["tasks"][j]))
            for k, parts in enumerate([a, b]):
                raw = [x.format(**labels) for x in block["frames"][i][k]]
                assert encode(tok, mode, raw) == expand(parts, tasks[j]), (
                    block["name"],
                    i,
                    j,
                )
        peak = max(peak, int(lengths.max()))
        count += lengths.size
        stages.append((tasks, frames, lengths))
    if measure:
        return dict(pairs=count, rows=2 * count, peak=peak)
    ids = np.zeros((count, 2, peak), dtype=np.int16)
    labels = np.empty(count, dtype=np.int64)
    index = 0
    for tasks, frames, lengths in stages:
        for i, (pos, neg, kind) in enumerate(frames):
            for j, t in enumerate(tasks):
                a, b = expand(pos, t), expand(neg, t)
                assert a != b
                ids[index, 0, : len(a)] = a
                ids[index, 1, : len(b)] = b
                labels[index] = kind
                index += 1
    assert index == count and ids.min() >= 0 and ids.max() < 32768
    return ids, labels, np.concatenate([ls.reshape(-1) for _, _, ls in stages])


def iterate(blocks):
    for block in blocks:
        for i, (a, b, k) in enumerate(block["frames"]):
            for j, t in enumerate(block["tasks"]):
                mapping = dict(zip(block["slots"], t))
                yield (
                    block["name"],
                    i,
                    j,
                    k,
                    [s.format(**mapping) for s in a],
                    [s.format(**mapping) for s in b],
                )
