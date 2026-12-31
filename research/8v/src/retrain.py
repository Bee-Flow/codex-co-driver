"""Optional sequential GPU replay in a fresh directory. A T4 may incur charges."""

from pathlib import Path
import os, json, subprocess, sys, hashlib, shutil

V = Path(__file__).resolve().parents[1]


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main(dest):
    dest.mkdir(parents=True, exist_ok=False)
    base = Path(os.environ["VBA"]).resolve()
    for name in ["rank", "action", "universal"]:
        mode = "rank" if name == "rank" else "action"
        w = dest / name
        w.mkdir()
        (w / "tokenizer.json").symlink_to(base / "tokenizer.json")
        (w / "bge.safetensors").symlink_to(base / "model.safetensors")
        spec = json.load(open(V / "run" / (name + ".spec.json")))
        (w / (mode + ".json")).symlink_to(V / "run" / (name + ".json"))
        if mode == "action":
            source = (
                V / "model/initial.f16"
                if name == "action"
                else dest / "action/action.f16"
            )
            if name == "universal":
                spec["init_sha"] = sha(source)
            assert sha(source) == spec["init_sha"]
            (w / "initial.f16").symlink_to(source)
        (w / (mode + ".spec.json")).write_text(json.dumps(spec))
        subprocess.run(
            [sys.executable, "-IB", str(V / "src/train.py"), mode], check=True, cwd=w
        )
        meta = json.load(open(w / (mode + ".final.json")))
        assert sha(w / (mode + ".f16")) == "".join(meta["sha"])
        print(name, meta["step"], meta["examples"], meta["selected"])


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--gpu-fit":
        raise SystemExit("Explicit --gpu-fit and a NEW target folder required.")
    main(Path(sys.argv[2]).resolve())
