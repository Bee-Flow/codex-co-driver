"""Fit compact linear probes on BGE embeddings on a GPU. Return every selected coefficient."""

from pathlib import Path
import sys, json, time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import net8s as s
import torch

start = time.monotonic()
d = json.load(open("../addon/data.json"))
n = d["n"]
c = d["c"]
w = s.base("../eval/bge/model.safetensors", "cpu")
ids, types, mask = s.inputs(d["ids"], "cpu")
with torch.inference_mode():
    x = torch.cat(
        [
            s.F.normalize(
                s.features(
                    w, s.embed(w, ids[j : j + 48], types[j : j + 48]), mask[j : j + 48]
                )[:, 0],
                dim=1,
            )
            for j in range(0, len(ids), 48)
        ]
    )
    x = x - x[: 2 * n].mean(0, keepdim=True)
    y = torch.tensor([1.0, -1.0] * n, device="cpu")
    records = []
    for lam in (0.01, 0.1, 1.0, 10.0):
        weights = torch.linalg.solve(
            x[: 2 * n].T @ x[: 2 * n] + lam * torch.eye(384, device="cpu"),
            x[: 2 * n].T @ y,
        )
        val = (x[2 * n :] @ weights).cpu().numpy()
        cut = float(
            max(0.0, max(val[1 : c * 2 : 2]), max(val[c * 2 + 10 : c * 2 + 24])) + 0.001
        )
        scores = dict(
            lam=lam,
            cut=cut,
            valid=int((val[: 2 * c : 2] > cut).sum()),
            holds=int((val[1 : 2 * c : 2] > cut).sum()),
            known_holds=int((val[2 * c + 10 : 2 * c + 24] > cut).sum()),
            dev=int((val[-48:] > cut).sum()),
        )
        records.append((scores, weights, val))
    choice = max(records, key=lambda item: (item[0]["valid"], -item[0]["lam"]))
    linear, weights, val = choice
    base_vec = torch.cat(
        [
            s.F.normalize(
                s.features(
                    w, s.embed(w, ids[j : j + 48], types[j : j + 48]), mask[j : j + 48]
                )[:, 0],
                dim=1,
            )
            for j in range(0, 2 * n, 48)
        ]
    )[: 2 * n].mean(0)
    coeff = [round(float(t), 8) for t in weights.cpu().tolist()]
    output = dict(
        sha=list([s.sha("../addon/data.json")[:32], s.sha("../addon/data.json")[32:]]),
        scores=[r[0] for r in records],
        selected=linear,
        weights=coeff,
        bias=float(-base_vec @ weights),
        dev_scores=[round(float(t), 6) for t in val[-48:]],
        seconds=round(time.monotonic() - start, 3),
        gpu="none (CPU)",
    )
    print(json.dumps(output, separators=(",", ":")))
