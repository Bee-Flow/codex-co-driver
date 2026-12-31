"""One continuous wall-budgeted LoRA run. Model selection sees development only."""

import os, sys, time, json, math, random, traceback, hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import torch, numpy as np
from torch.nn import functional as F
import intent_model as im
from compile_data import arrays
from bank import CATEGORIES

START = time.monotonic()


def atomic(f, content):
    q = Path(f + ".part")
    q.write_bytes(content)
    q.replace(f)


def note(state, **kw):
    d = dict(state=state, wall=round(time.monotonic() - START, 2), **kw)
    blob = json.dumps(d, allow_nan=False)
    atomic("status.json", blob.encode())
    print(blob, flush=True)


def loadpart(bank, tok, dev):
    ids, labels, lengths = arrays(bank, tok)
    # Store WordPiece IDs in int16. The vocabulary fits in the nonnegative range.
    assert ids.min() >= 0 and ids.max() < 32768
    return (
        torch.as_tensor(ids, device=dev),
        torch.as_tensor(labels, device=dev),
        lengths,
    )


def getbatch(part, idx):
    x, y, lens = part
    n = min(x.shape[-1], 8 * ((int(lens[idx].max()) + 7) // 8))
    ids = x[torch.as_tensor(idx, device=x.device), :, :n].reshape(-1, n).long()
    b = (ids == 102).long()
    types = (b.cumsum(1) - b).clamp(0, 1) * ids.ne(0)
    return ids, types, y[torch.as_tensor(idx, device=x.device)]


@torch.no_grad()
def assess(w, p, part):
    # Evaluate the actual precision of the exported low-rank checkpoint.
    n = len(part[2])
    xs = []
    pquant = {k: t.half().float() for k, t in p.items()}
    for j in range(0, n, 96):
        ids, typ, _ = getbatch(part, np.arange(j, min(n, j + 96)))
        xs.append(im.forward(w, pquant, ids, typ)[:, 0].reshape(-1, 2))
    margins = torch.cat(xs).float().cpu().numpy()
    assert np.isfinite(margins).all()
    categories = part[1].cpu().numpy()
    yes, no = margins.T
    valid = (yes > 0) & (no <= 0)
    rates = {
        k: round(float(valid[categories == i].mean()), 5)
        for i, k in enumerate(CATEGORIES)
    }
    loss = np.logaddexp(0, -yes).mean() + 1.5 * np.logaddexp(0, no).mean()
    score = (
        0.55 * float(valid.mean())
        + 0.25 * min(rates.values())
        + 0.20 * float((no <= 0).mean())
        - 0.025 * float(loss)
    )
    return dict(
        pairs=n,
        both=int(valid.sum()),
        false=int((no > 0).sum()),
        yes=int((yes > 0).sum()),
        ordered=int((yes > no).sum()),
        worst=min(rates.values()),
        rates=rates,
        loss=round(float(loss), 6),
        quality=round(score, 6),
    ), margins


def train():
    config = json.load(open("spec.json"))
    seed = config["seed"]
    seconds = config["seconds"]
    assert 1200 <= seconds <= 1800 and torch.cuda.is_available()
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.set_num_threads(2)
    dev = "cuda"
    assert im.b.sha("bank.json") == config["bank_sha"]
    tok = im.tokenizer("tokenizer.json")
    w = im.b.base("bge.safetensors", dev)
    bank = json.load(open("bank.json"))
    assert set(bank) == {"train", "dev"}
    note(
        "compiling",
        device=torch.cuda.get_device_name(0),
        torch_version=str(torch.__version__),
    )
    validation = loadpart(bank["dev"], tok, dev)
    trainset = loadpart(bank["train"], tok, dev)
    del bank
    p = im.init(dev)
    params = sum(t.numel() for t in p.values())
    total = len(trainset[2])
    optimizer = torch.optim.AdamW(
        [
            {"params": [v for k, v in p.items() if not k.startswith("out.")]},
            {"params": [p["out.weight"], p["out.bias"]]},
        ],
        lr=0.0003,
        weight_decay=0.012,
        foreach=False,
    )
    scaler = torch.amp.GradScaler("cuda", init_scale=128, growth_interval=1500)
    batch = config["batch_pairs"]
    checks = []
    best = -1e9
    beststep = -1
    step = 0
    ep = 0
    rows = 0
    skips = 0
    valid_seconds = 0.0
    last_report = -100
    last_eval = -10000
    tokens = 0
    torch.cuda.synchronize()
    start = time.monotonic()
    lossval = 0.0
    lossn = 0

    def progress():
        now = time.monotonic() - start
        return dict(
            elapsed=round(now, 3),
            budget=seconds,
            epoch=ep,
            step=step,
            skipped=skips,
            examples=rows,
            total=2 * total,
            unique=min(rows, 2 * total),
            tokens=tokens,
            trainable=params,
            selected_step=beststep,
            eval_seconds=round(valid_seconds, 2),
            device=torch.cuda.get_device_name(0),
            torch_version=str(torch.__version__),
            memory_MiB=round(torch.cuda.max_memory_allocated() / 2**20, 2),
        )

    stop = False
    while not stop:
        ep += 1
        # Randomize the complete bank once per epoch. Bucket only within a small shuffled window.
        order = np.random.permutation(total)
        for start_idx in range(0, total, batch * 24):
            window = order[start_idx : start_idx + batch * 24]
            group = window[np.argsort(trainset[2][window], kind="stable")]
            groups = [group[i : i + batch] for i in range(0, len(group), batch)]
            random.shuffle(groups)
            for idx in groups:
                t = time.monotonic() - start
                if t >= seconds:
                    stop = True
                    break
                ids, typ, domain = getbatch(trainset, idx)
                frac = min(1.0, t / seconds)
                ratio = min(1.0, 0.04 + frac / 0.045) * (
                    0.18 + 0.82 * (0.5 + 0.5 * math.cos(frac * math.pi))
                )
                optimizer.param_groups[0]["lr"] = 0.00045 * ratio
                optimizer.param_groups[1]["lr"] = 0.00065 * ratio
                optimizer.zero_grad(set_to_none=True)
                with torch.autocast("cuda", dtype=torch.float16):
                    result = im.forward(w, p, ids, typ, True)
                margins = result[:, 0].view(-1, 2)
                yes, no = margins.unbind(1)
                binary = (
                    0.45 * (F.softplus(-yes) + 0.01 * yes).mean()
                    + 0.55 * (F.softplus(no) - 0.01 * no).mean()
                )
                contrast = F.softplus(no - yes + 0.6).mean()
                kind = F.cross_entropy(
                    result[:, 1:], domain.repeat_interleave(2), label_smoothing=0.04
                )
                loss = binary + 0.25 * contrast + 0.045 * kind
                scaler.scale(loss).backward()
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(list(p.values()), 1.0)
                prev = scaler.get_scale()
                scaler.step(optimizer)
                scaler.update()
                skips += int(scaler.get_scale() < prev)
                step += 1
                rows += 2 * len(idx)
                tokens += int(ids.ne(0).sum().item())
                lossval += float(loss.detach())
                lossn += 1
                if not math.isfinite(lossval) or skips > max(12, step * 0.02):
                    raise RuntimeError("unstable optimization")
                now = time.monotonic() - start
                if (now >= 48 and (last_eval < 0 or now - last_eval >= 125)) or (
                    seconds - now < 28 and last_eval < seconds - 50
                ):
                    ev = time.monotonic()
                    stats, _ = assess(w, p, validation)
                    valid_seconds += time.monotonic() - ev
                    last_eval = time.monotonic() - start
                    if stats["quality"] > best:
                        best = stats["quality"]
                        beststep = step
                        atomic("best.f16", im.arr(p).tobytes())
                    checks.append(dict(step=step, elapsed=round(last_eval, 2), **stats))
                    atomic("curve.json", json.dumps(checks).encode())
                if now - last_report >= 25 or step == 1:
                    note(
                        "training",
                        **progress(),
                        train_loss=round(lossval / lossn, 5),
                        validation=checks[-1] if checks else None,
                    )
                    last_report = now
                    lossval = 0.0
                    lossn = 0
            if stop:
                break
    torch.cuda.synchronize()
    runtime = progress()
    assert beststep >= 0 and step > 0
    selected = im.from_array(np.fromfile("best.f16", dtype="<f2"), dev)
    stats, chosen = assess(w, selected, validation)
    assert abs(best - stats["quality"]) < 0.0001
    digest = im.b.sha("best.f16")
    summary = dict(
        **runtime,
        selected=stats,
        sha=[digest[:32], digest[32:]],
        sample=np.round(chosen[:24].astype("float64"), 6).tolist(),
    )
    atomic("final.json", json.dumps(summary).encode())
    note("complete", **summary)


if __name__ == "__main__":
    try:
        train()
    except Exception as exc:
        note("failed", exception=type(exc).__name__, reason=str(exc)[:280])
        traceback.print_exc()
        raise
