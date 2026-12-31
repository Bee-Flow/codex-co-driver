"""Canonical English conversations. The final utterance alone intentionally does not identify the label."""

from pathlib import Path
import csv, json, random, re, hashlib, collections

SEED = 820271
CATEGORIES = ("condition", "reversal", "quotation", "scope", "direct", "continuation")


def parse(path):
    for line in path.read_text().splitlines():
        if line.strip():
            yield tuple(x.strip() for x in line.split("|"))


def norm(s):
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def group(category, rows, minimum):
    # Keep almost identical frames in one partition, including swapped paraphrases.
    # A high-overlap component must never straddle selection and training.
    idx = collections.defaultdict(list)
    hist = []
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, r in enumerate(rows):
        words = norm(" ".join(r[1:])).split()
        grams = set(zip(words, words[1:], words[2:]))
        hits = collections.Counter()
        for g in grams:
            hits.update(idx[g])
            idx[g].append(i)
        for k, num in hits.items():
            if 2 * num >= 0.76 * (len(grams) + hist[k]):
                parent[find(k)] = find(i)
        hist.append(len(grams))
    components = collections.defaultdict(list)
    for i, r in enumerate(rows):
        components[find(i)].append(r)
    members = list(components.values())
    random.Random(SEED + category).shuffle(members)
    out = dict(train=[], dev=[], cal=[])
    n = min(max(2, round(len(rows) * 0.06)), minimum)
    for block in members:
        choices = [
            k
            for k in ("dev", "cal")
            if len(out[k]) < n and len(out[k]) + len(block) <= n + 3
        ]
        dest = min(choices, key=lambda k: len(out[k])) if choices else "train"
        out[dest].extend(block)
    assert all(out.values()), category
    return out


def render(frame, task):
    return [t.replace("{task}", task[1]).replace("{item}", task[2]) for t in frame[1:]]


def build(root):
    tasks = []
    frames = []
    used = set()
    seen = set()
    count = collections.Counter()
    orig = collections.Counter()
    reject = []
    for groupdir in sorted(root.iterdir()):
        for path in sorted(groupdir.glob("*.txt")):
            if path.name not in ("tasks.txt", "pairs.txt", "advanced.txt"):
                continue
            for line, r in enumerate(parse(path), start=1):
                key = groupdir.name + "/" + path.name
                orig[key] += 1
                if path.name == "tasks.txt":
                    assert (
                        len(r) == 3
                        and all(r)
                        and not any("{" in t or "}" in t for t in r)
                    ), (key, line)
                    nk = norm(r[1])
                    if nk in used:
                        reject.append([key, line, "task duplicate"])
                        continue
                    used.add(nk)
                    tasks.append(r)
                else:
                    assert len(r) == 7 and all(r) and r[0] in CATEGORIES, (key, line)
                    if any("{" in t or "}" in t for t in render(r, ("", "x", "y"))):
                        raise ValueError((key, line, "placeholders"))
                    if not all("{task}" in " ".join(arm) for arm in (r[1:4], r[4:])):
                        raise ValueError((key, line, "missing task"))
                    a, b = [tuple(norm(t) for t in arm) for arm in (r[1:4], r[4:])]
                    if a == b or a in seen or b in seen:
                        reject.append([key, line, "indistinguishable or repeated side"])
                        continue
                    seen.update((a, b))
                    frames.append(r)
                count[key] += 1
    # Hold out scenario wording and entire task domains independently of each other.
    domains = collections.defaultdict(list)
    for r in tasks:
        domains[norm(r[0])].append(r)
    blocks = list(domains.values())
    random.Random(SEED).shuffle(blocks)
    tasksplit = dict(train=[], dev=[], cal=[])
    for block in blocks:
        dest = next(
            (k for k in ("dev", "cal") if len(tasksplit[k]) < 20 and len(block) <= 6),
            "train",
        )
        tasksplit[dest] += block
    out = {k: dict(frames=[], tasks=ts) for k, ts in tasksplit.items()}
    for j, c in enumerate(CATEGORIES):
        f = [r for r in frames if r[0] == c]
        if len(f) < 10:
            raise ValueError(("too few", c, len(f)))
        for k, v in group(j, f, 15).items():
            out[k]["frames"].extend(v)
    summary = {}
    for k, data in out.items():
        fs = data["frames"]
        ts = data["tasks"]
        assert ts and fs
        counts = collections.Counter(f[0] for f in fs)
        matched = sum(norm(f[3]) == norm(f[6]) for f in fs)
        summary[k] = dict(
            tasks=len(ts),
            domains=len(set(norm(r[0]) for r in ts)),
            frames=len(fs),
            categories=counts,
            equal_final=matched,
            pairs=len(fs) * len(ts),
            conversations=len(fs) * len(ts) * 2,
        )
    return out, dict(raw=orig, accepted=count, rejected=reject, stats=summary)


if __name__ == "__main__":
    U = Path(__file__).resolve().parents[1]
    bank, report = build(U / "authors")
    raw = json.dumps(bank, ensure_ascii=False, separators=(",", ":")).encode()
    report["sha256"] = hashlib.sha256(raw).hexdigest()
    (U / "run/bank.json").write_bytes(raw)
    (U / "logs/bank.json").write_text(json.dumps(report, indent=2))
    print(report["stats"], len(report["rejected"]))
