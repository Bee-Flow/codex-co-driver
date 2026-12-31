"""Offline advisory model. Never converts intent into tool permissions."""

import json, sys, argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import context as ctx
import intent_model as im
import torch, numpy as np


def prepare(tok, data):
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    msg = data.get("current_user")
    if not isinstance(msg, str) or not msg.strip():
        raise ValueError("missing current user instruction")
    if "events" in data:
        if not isinstance(data["events"], list) or not all(
            isinstance(data.get(k), str) and data[k].strip()
            for k in ("project", "task")
        ):
            raise ValueError("provide trusted project and task IDs")
        if any(
            not isinstance(e, dict)
            or not all(
                isinstance(e.get(k), str)
                for k in ("project", "task", "prior", "observation")
            )
            for e in data["events"]
        ):
            raise ValueError("invalid history")
        entries = [ctx.Event(**e) for e in data["events"]]
        triple = ctx.select(entries, data["project"], data["task"], msg)
        mode = "linked events"
    else:
        if not all(
            isinstance(data.get(k), str) and data[k].strip()
            for k in ("prior_user", "observation")
        ):
            raise ValueError("provide prior user and project observation")
        triple = data["prior_user"], data["observation"], msg
        mode = "provided context"
    return ctx.tokenize(tok, triple), mode


class Reader:
    def __init__(self, base, model):
        cfg = json.loads((model / "config.json").read_text())
        self.tok = im.tokenizer(base / "tokenizer.json")
        self.w = im.b.base(base / "model.safetensors", "cpu")
        self.cut = cfg["conservative_cut"]
        if not (
            cfg["max_tokens"] == im.LIMIT
            and self.cut >= 0
            and np.isfinite(self.cut)
            and im.b.sha(model / "intent.f16") == cfg["adapter_sha256"]
        ):
            raise ValueError("check model manifest")
        self.p = im.from_array(np.fromfile(model / "intent.f16", dtype="<f2"))

    def inspect(self, data):
        r = {"action_authorized": False, "mode": "offline"}
        try:
            ids, source = prepare(self.tok, data)
        except (ValueError, TypeError, KeyError):
            return dict(
                r, intent="unresolved", reason="missing, invalid or excessive context"
            )
        z = float(im.score_rows(self.w, self.p, [ids])[0, 0])
        if not np.isfinite(z):
            return dict(r, intent="unresolved", reason="invalid score")
        return dict(
            r,
            source=source,
            tokens=len(ids),
            margin=round(z, 5),
            intent="edit_requested"
            if z > self.cut
            else "hold_or_report"
            if z <= 0
            else "unresolved",
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base", required=True, type=Path)
    cli.add_argument(
        "--model", type=Path, default=Path(__file__).resolve().parents[1] / "model"
    )
    args = cli.parse_args()
    torch.set_num_threads(4)
    reader = Reader(args.base, args.model)
    for line in sys.stdin:
        try:
            print(json.dumps(reader.inspect(json.loads(line))), flush=True)
        except json.JSONDecodeError:
            print(
                json.dumps(
                    {
                        "intent": "unresolved",
                        "action_authorized": False,
                        "reason": "invalid JSON",
                    }
                ),
                flush=True,
            )
