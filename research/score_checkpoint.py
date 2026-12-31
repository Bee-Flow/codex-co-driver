"""Score a staged Co-Driver checkpoint on caller-supplied JSON lines."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PHASES = ROOT / "research"
TOK_SHA = "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"


def verified_model(phase, name):
    manifest = json.loads((ROOT / "models/manifest.json").read_text())
    for item in manifest:
        reference = item.get("archive_member", item.get("workspace_source"))
        logical_name = Path(reference).stem
        if "/v1/" in "/" + reference:
            logical_name = "v1-" + logical_name
        if item["phase"].lower() == phase and logical_name == name:
            path = ROOT / item["path"]
            if item.get("parts") and not path.is_file():
                raise SystemExit("Assemble the checkpoint first with python3 -IB tools/models.py restore")
            data = path.read_bytes()
            if len(data) != item["bytes"] or sha256(data).hexdigest() != item["sha256"]:
                raise ValueError(f"Integrity check failed for {path.name}")
            return path
    raise ValueError(f"Unknown checkpoint {phase}/{name}")


def early_scorer(args, path):
    from tokenizers import Tokenizer
    import net8s

    tokenizer_path = args.base / "tokenizer.json"
    if net8s.sha(tokenizer_path) != TOK_SHA:
        raise ValueError("Tokenizer integrity check failed")
    tok = Tokenizer.from_file(str(tokenizer_path))
    tok.no_truncation()
    tok.no_padding()
    weights = net8s.base(args.base / "model.safetensors", "cpu")
    weights.update(net8s.load_file(str(path)))
    eligibility = "scope" if args.phase == "8s" else "action"
    config_path = ROOT / "models" / args.phase / (args.checkpoint + ".json")
    cfg = json.loads(config_path.read_text())
    if eligibility == "scope":
        threshold = cfg["threshold"]
    else:
        cpu, gpu = cfg["cpu"], cfg["gpu"]
        parity = cfg["drift"] < 0.01
        qualifies = cpu["known"][0] >= 9 and cpu["known"][1] == 0
        if not parity and not (qualifies and cpu["epoch"] == gpu["epoch"]):
            raise ValueError("Historical CPU qualification gate failed")
        threshold = (gpu if parity else cpu)["cut"]

    def score(row):
        fields = [row["goal"], row["change"]] if eligibility == "scope" else [row["current_user"]]
        ids = tok.encode(*fields).ids
        if ids[0] != 101 or len(ids) > (192 if eligibility == "scope" else 128):
            raise ValueError("Input exceeds the checkpoint's supported bounds")
        if ids.count(102) != len(fields):
            raise ValueError("Invalid input separators")
        with net8s.torch.inference_mode():
            logit = float(net8s.predict(weights, [ids])[0])
        return {"head": eligibility, "logit": logit, "threshold": threshold}

    return score


def adapter_scorer(args, path):
    import numpy as np
    import intent_model as im

    tok = im.tokenizer(args.base / "tokenizer.json")
    weights = im.b.base(args.base / "model.safetensors", args.device)
    params = im.from_array(np.fromfile(path, dtype="<f2"), args.device)
    mode = "rank" if args.checkpoint.endswith("rank") else "action"
    if args.phase == "8u":
        import predict

        def encode(row):
            return predict.prepare(tok, row)[0]
    else:
        import codec

        def encode(row):
            fields = (
                ("query", "passage") if mode == "rank"
                else ("prior_user", "observation", "current_user")
            )
            return codec.encode(tok, mode, [row[k] for k in fields])

    def score(row):
        value = float(im.score_rows(weights, params, [encode(row)])[0, 0])
        result = {"head": mode, "logit": value}
        if args.phase == "8u":
            cfg = json.loads((ROOT / "models/8u/config.json").read_text())
            cut = cfg["conservative_cut"]
            result["intent"] = (
                "edit_requested" if value > cut else "hold_or_report" if value <= 0
                else "unresolved"
            )
        return result

    return score


def speech_act_scorer(args, path):
    import brain

    # The archived Brain expects the public base under this filename.
    # Load through its verified primitives so callers can keep the public
    # checkpoint in its standard layout.
    model = brain.Brain.__new__(brain.Brain)
    model.dev = brain.need()
    model.w = brain.base(args.base / "model.safetensors", model.dev)
    model.tok = brain.im.tokenizer(args.base / "tokenizer.json")
    model.p = brain.restore(path, model.dev)
    fit_name = "r2_fit.json" if args.checkpoint == "r2_adapter" else "fit.json"
    fit = json.loads((ROOT / "models/8y" / fit_name).read_text())

    def score(row):
        logits = model.logits([row["current_user"]])[0]
        probabilities = (logits / fit["temperature"]).softmax(0).tolist()
        return dict(zip(brain.LABELS, probabilities))

    return score


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("8s", "8t", "8u", "8v", "8w", "8x", "8y"))
    parser.add_argument("checkpoint")
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "cuda:0"))
    args = parser.parse_args()
    args.device = args.device or ("cuda:0" if args.phase in ("8x", "8y") else "cpu")
    if args.phase in ("8s", "8t", "8u") and args.device != "cpu":
        parser.error("Use CPU for this entry point")
    if args.phase == "8y" and args.device != "cuda:0":
        parser.error("8Y requires CUDA")

    path = verified_model(args.phase, args.checkpoint)
    if args.phase in ("8s", "8t") and path.suffix == ".safetensors":
        sys.path.insert(0, str(PHASES / args.phase / "run"))
        score = early_scorer(args, path)
    elif args.phase == "8y" and args.checkpoint in ("adapter", "r2_adapter"):
        sys.path[:0] = [str(PHASES / "8y/src"), str(PHASES / "8y/ref")]
        score = speech_act_scorer(args, path)
    elif args.phase in ("8u", "8v", "8w", "8x") and path.suffix == ".f16":
        sys.path.insert(0, str(PHASES / args.phase / "src"))
        score = adapter_scorer(args, path)
    else:
        parser.error("The selected historical reference has no scorer in this entry point")

    for line in sys.stdin:
        result = score(json.loads(line))
        print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
