"""Two independent T4 fits, pairwise ranking and contextual classification. No holdout data."""

import os, sys, time, json, math, random, traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import torch, numpy as np
from torch.nn import functional as F
import intent_model as im
from codec import compile_all


def save(path, data):
    p = Path(path + ".part")
    p.write_bytes(
        data if isinstance(data, bytes) else json.dumps(data, allow_nan=False).encode()
    )
    p.replace(path)


def part(tok, mode, blocks, device):
    ids, y, lens = compile_all(tok, mode, blocks)
    return torch.as_tensor(ids, device=device), torch.as_tensor(y, device=device), lens


def get(z, ix):
    x, y, lens = z
    n = min(x.shape[-1], 8 * ((int(lens[ix].max()) + 7) // 8))
    idx = torch.as_tensor(ix, device=x.device)
    ids = x[idx, :, :n].reshape(-1, n).long()
    b = ids.eq(102).long()
    typ = (b.cumsum(1) - b) * ids.ne(0)
    return ids, typ, y[idx]


def lossfn(mode, scores, kind):
    pos, neg = scores[:, 0].reshape(-1, 2).unbind(1)
    pair = F.softplus(neg - pos + 0.55).mean()
    if mode == "rank":
        return pair + 0.075 * (F.softplus(-pos) + F.softplus(neg)).mean()
    # False edits are costlier. Separate contradiction / unknown targets are only
    # available on three-way annotations, never inferred from ordinary negatives.
    binary = (
        0.40 * (F.softplus(-pos) + 0.015 * pos).mean()
        + 0.60 * (F.softplus(neg) - 0.015 * neg).mean()
    )
    target = torch.stack([torch.zeros_like(kind), kind], dim=1).flatten()
    ok = (kind > 0).repeat_interleave(2)
    aux = F.cross_entropy(
        scores[:, 1:4], target.clamp(0, 2), label_smoothing=0.025, reduction="none"
    )
    return binary + 0.24 * pair + 0.33 * (aux * ok).sum() / ok.sum().clamp_min(1)


@torch.inference_mode()
def assess(w, p, dev, mode, size=96):
    x, y, lens = dev
    quant = {k: t.half().float() for k, t in p.items()}
    parts = []
    for j in range(0, len(lens), size):
        a, b, _ = get(dev, np.arange(j, min(len(lens), j + size)))
        parts.append(im.forward(w, quant, a, b))
    logits = torch.cat(parts).float().cpu().numpy()
    assert np.isfinite(logits).all()
    z = logits[:, 0].reshape(-1, 2)
    pos, neg = z.T
    order = float(np.mean(pos > neg))
    correct = float(np.mean((pos > 0) & (neg <= 0)))
    fp = float(np.mean(neg > 0))
    tp = float(np.mean(pos > 0))
    labels = y.cpu().numpy()
    loss = float(np.logaddexp(0.0, neg - pos).mean())
    kinds = np.stack([np.zeros_like(labels), labels], axis=1).reshape(-1)
    mask = np.repeat(labels > 0, 2)
    nl = (
        float(np.mean(logits[:, 1:4][mask].argmax(1) == kinds[mask]))
        if mask.any()
        else 0.0
    )
    score = (
        order - 0.04 * loss
        if mode == "rank"
        else 0.50 * correct + 0.30 * (1 - fp) + 0.12 * tp + 0.08 * nl
    )
    return dict(
        pairs=len(lens),
        ordered=round(order, 6),
        complete=round(correct, 6),
        false=round(fp, 6),
        recall=round(tp, 6),
        nli=round(nl, 6),
        loss=round(loss, 6),
        quality=round(score, 7),
    ), z


def run(mode):
    cfg = json.load(open(mode + ".spec.json"))
    assert mode in ("rank", "action") and im.b.sha(mode + ".json") == cfg["sha"]
    data = json.load(open(mode + ".json"))
    assert set(data) == {"train", "dev"}
    assert torch.cuda.is_available()

    def note(s, **kv):
        save(mode + ".status.json", dict(state=s, **kv))

    note("compiling")
    seed = cfg["seed"]
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.set_num_threads(2)
    tok = im.tokenizer("tokenizer.json")
    w = im.b.base("bge.safetensors", "cuda")
    tr = part(tok, mode, data["train"], "cuda")
    dev = part(tok, mode, data["dev"], "cuda")
    p = im.init("cuda")
    if mode == "action":
        assert im.b.sha("initial.f16") == cfg["init_sha"]
        arr = im.from_array(np.fromfile("initial.f16", dtype="<f2"), "cuda")
        with torch.no_grad():
            for n, val in p.items():
                if n.startswith("out."):
                    val[:1].copy_(arr[n][:1])
                else:
                    val.copy_(arr[n])
    steps = 0
    skips = 0
    rows = 0
    valid = 0
    tokens = 0
    curve = []
    best = -1e9
    beststep = 0
    last = 0
    lossval = 0.0
    lossn = 0
    n = len(tr[2])
    bs = cfg["batch"]
    epochs = cfg["epochs"]
    limit = cfg["max_seconds"]
    opt = torch.optim.AdamW(
        list(p.values()), lr=0.0004, weight_decay=0.01, foreach=False
    )
    scaler = torch.amp.GradScaler("cuda", init_scale=128, growth_interval=1500)
    start = time.monotonic()
    lastnote = -55

    def meter():
        return dict(
            elapsed=round(time.monotonic() - start, 3),
            max_seconds=limit,
            step=steps,
            plan_steps=epochs * math.ceil(n / bs),
            skipped=skips,
            examples=rows,
            unique=min(rows, 2 * n),
            available=n * 2,
            selected_step=beststep,
            validation_seconds=round(valid, 2),
            device=torch.cuda.get_device_name(0),
        )

    def check():
        nonlocal best, beststep, valid, last
        t = time.monotonic()
        stats, z = assess(w, p, dev, mode)
        valid += time.monotonic() - t
        last = steps
        if stats["quality"] > best:
            best = stats["quality"]
            beststep = steps
            save(mode + ".f16", im.arr(p).tobytes())
        curve.append(dict(**stats, step=steps, examples=rows))
        save(mode + ".curve.json", curve)

    stop = False
    for epoch in range(epochs):
        order = np.random.permutation(n)
        for offset in range(0, n, bs * 24):
            window = order[offset : offset + bs * 24]
            idx = window[np.argsort(tr[2][window], kind="stable")]
            groups = [idx[j : j + bs] for j in range(0, len(idx), bs)]
            random.shuffle(groups)
            for batch in groups:
                elapsed = time.monotonic() - start
                if elapsed >= limit:
                    stop = True
                    break
                ids, typ, kinds = get(tr, batch)
                pct = max(rows / (2 * n * epochs), elapsed / limit)
                opt.param_groups[0]["lr"] = (
                    cfg["lr"]
                    * min(1.0, 0.07 + pct / 0.05)
                    * (0.15 + 0.85 * (0.5 + 0.5 * math.cos(math.pi * pct)))
                )
                opt.zero_grad(set_to_none=True)
                with torch.autocast("cuda", dtype=torch.float16):
                    scores = im.forward(w, p, ids, typ, True)
                loss = lossfn(mode, scores, kinds)
                scaler.scale(loss).backward()
                scaler.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(list(p.values()), 1.0)
                prev = scaler.get_scale()
                scaler.step(opt)
                scaler.update()
                skips += int(scaler.get_scale() < prev)
                lossval += float(loss.detach())
                lossn += 1
                steps += 1
                rows += 2 * len(batch)
                tokens += int(ids.ne(0).sum().item())
                if not math.isfinite(lossval) or skips > max(12, steps * 0.02):
                    raise ValueError("unstable training")
                if steps - last >= cfg["eval_every"] or (not curve and steps >= 220):
                    check()
                if elapsed - lastnote >= 25:
                    note(
                        "training",
                        **meter(),
                        loss=round(lossval / lossn, 5),
                        best=round(best, 5),
                    )
                    lossval = 0.0
                    lossn = 0
                    lastnote = elapsed
            if stop:
                break
        if stop:
            break
    if last != steps:
        check()
    meta = meter()
    chosen = im.from_array(np.fromfile(mode + ".f16", dtype="<f2"), "cuda")
    stats, z = assess(w, chosen, dev, mode)
    assert abs(best - stats["quality"]) < 0.00005
    sha = im.b.sha(mode + ".f16")
    save(
        mode + ".final.json",
        dict(
            **meta,
            nonpad_count=tokens,
            mode=mode,
            torch_version=str(torch.__version__),
            selected=stats,
            sha=[sha[:32], sha[32:]],
            sample=np.round(z[:16].astype("float64"), 6).tolist(),
            trainable=len(im.arr(chosen)),
        ),
    )
    note("complete", **meta)


if __name__ == "__main__":
    mode = sys.argv[1]
    try:
        run(mode)
    except Exception as e:
        traceback.print_exc()
        save(
            mode + ".status.json",
            dict(state="failed", reason=str(e)[:250], exception=type(e).__name__),
        )
        raise
