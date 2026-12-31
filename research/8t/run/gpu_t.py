"""One reproducible T4 job for phase 8T. Both seed ranges start from the frozen base.
Prepare tokens.json locally. Set the current directory to the Colab job directory.
Copy the two network modules and the input files before running this entry point.
"""

from pathlib import Path
import sys, time, json, requests, torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fit_t as ft

base = Path("bge.safetensors")
if not base.exists():
    url = "https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/model.safetensors"
    with requests.get(url, timeout=(15, 80), stream=True) as resp:
        resp.raise_for_status()
        with base.open("wb") as out:
            for chunk in resp.iter_content(2**20):
                out.write(chunk)
begin = time.monotonic()
prep = ft.prepared(base, "tokens.json", "cuda")
fits = [ft.fit(prep, seed, 4) for seed in [824, 825, 826]]
torch.cuda.synchronize()
stats = dict(
    fits=fits,
    gpu=torch.cuda.get_device_name(0),
    time_s=round(time.monotonic() - begin, 3),
    peak_MiB=round(torch.cuda.max_memory_allocated() / 2**20, 2),
    torch_version=str(torch.__version__),
    digest=True,
)
Path("gpu.json").write_text(json.dumps(stats, indent=2))
