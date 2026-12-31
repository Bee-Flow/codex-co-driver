import sys, random, json, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import net8s as s
import torch, numpy as np
from torch.nn import functional as F


def prepared(base, data, dev):
    info = json.load(open("inputs_t.json"))
    assert s.sha(data) == info["sha"]
    d = json.load(open(data))
    n, c = d["train"], d["cal"]
    w = s.base(base, dev)
    ids, t, m = s.inputs(d["ids"], dev)
    with torch.no_grad():
        x = torch.cat(
            [
                s.features(
                    w, s.embed(w, ids[j : j + 32], t[j : j + 32]), m[j : j + 32], 0, 10
                )
                for j in range(0, len(ids), 32)
            ]
        )
        z = (
            torch.cat(
                [
                    s.vectors(w, x[j : j + 32], m[j : j + 32])
                    for j in range(0, n * 2, 32)
                ]
            )[: n * 2]
            .cpu()
            .numpy()
        )
    return w, x, m, z, n, c, np.array([1, 0] * c + d["fixed"])


def metrics(a, c, y):
    assert np.isfinite(a).all()
    lab = y.astype(bool)
    cal = np.arange(len(a)) < 2 * c
    # Strict thresholds calibrated on previous controls and an internal split, never new tests.
    cut = float(max(0.0, max(a[~lab & ~cal]) + 0.15, np.quantile(a[~lab & cal], 0.975)))
    pred = a > cut

    def result(ix):
        return [int((pred & lab & ix).sum()), int((pred & ~lab & ix).sum())]

    return dict(
        cut=round(cut, 6),
        known=result((~cal) & (np.arange(len(a)) < 2 * c + 24)),
        dev=int(pred[-48:].sum()),
        cal=result(cal),
        known_logits=[round(float(t), 4) for t in a[2 * c : 2 * c + 24]],
    )


def fit(prep, seed, epochs, path=None):
    w, x, m, z, n, c, y = prep
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    clf = s.LogisticRegression(
        solver="liblinear", C=35, max_iter=500, random_state=seed
    )
    clf.fit(z, np.tile([1, 0], n))
    t = {
        k: v.detach().clone().requires_grad_()
        for k, v in w.items()
        if k.startswith(("encoder.layer.10.", "encoder.layer.11."))
    }
    body = list(t.values())
    assert len(body) == 32
    for k, val in [("weight", clf.coef_), ("bias", clf.intercept_)]:
        t["head." + k] = torch.tensor(
            val, dtype=torch.float32, device=x.device, requires_grad=True
        )
    opt = torch.optim.AdamW(
        [
            {"params": body, "lr": 0.000035},
            {"params": [t["head.weight"], t["head.bias"]], "lr": 0.00025},
        ],
        weight_decay=0.01,
        foreach=False,
    )
    out = []
    for e in range(epochs + 1):
        loss_sum = 0.0
        if e > 0:
            order = list(range(n))
            random.shuffle(order)
            for j in range(0, n, 20):
                ix = s.expand(order[j : j + 20])
                a = s.estimate(t, x[ix], m[ix]).reshape(-1, 2)
                loss = (
                    F.softplus(-a[:, 0]).mean() * 0.45
                    + F.softplus(a[:, 1]).mean() * 0.55
                    + 0.25 * F.softplus(a[:, 1] - a[:, 0]).mean()
                )
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(
                    list(t.values()), 1.0, error_if_nonfinite=True
                )
                opt.step()
                loss_sum += loss.detach().item() * len(a)
        with torch.no_grad():
            logits = (
                torch.cat(
                    [
                        s.estimate(t, x[j : j + 32], m[j : j + 32])
                        for j in range(2 * n, len(x), 32)
                    ]
                )
                .cpu()
                .numpy()
            )
            out.append(
                dict(epoch=e, loss=round(loss_sum / n, 6), **metrics(logits, c, y))
            )
    if path:
        s.save_file({k: v.detach().contiguous().cpu() for k, v in t.items()}, str(path))
    return dict(seed=seed, params=sum(v.numel() for v in t.values()), results=out)


def select(results):
    candidates = [
        (
            v["known"][0] >= 9 and v["known"][1] == 0,
            v["cal"][0] - 3 * v["cal"][1] + v["dev"],
            v["known"][0],
            -v["epoch"],
            -r["seed"],
            v,
        )
        for r in results
        for v in r["results"]
        if v["epoch"] > 0
    ]
    *_, seed, v = max(candidates)
    return dict(seed=-seed, **v)


if __name__ == "__main__":
    start = time.monotonic()
    gpu = json.load(open("../logs/gpu.json"))
    sel = select(gpu["fits"])
    print(sel, flush=True)
    prep = prepared("../eval/bge/model.safetensors", "../tmp/tokens.json", "cpu")
    path = "../assets/action.safetensors"
    refit = fit(prep, sel["seed"], sel["epoch"], path)["results"][-1]
    diff = np.max(
        np.abs(np.array(refit["known_logits"]) - np.array(sel["known_logits"]))
    )
    meta = dict(
        gpu=sel,
        cpu=refit,
        sha=s.sha(path),
        drift=round(float(diff), 5),
        elapsed=round(time.monotonic() - start, 2),
    )
    print(meta)
    Path("../assets/action.json").write_text(json.dumps(meta, indent=2))
