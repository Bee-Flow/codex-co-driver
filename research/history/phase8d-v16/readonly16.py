"""OS boundary demonstration on a disposable synthetic project, never a live harness."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

assert __debug__
os.umask(0o077)
root = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent, prefix="rights-"))
print(root.name)
script = """
import errno,json,os
from pathlib import Path
p=Path('/task/input')
assert p.read_text()=='fixture' and not Path('/home').exists()
assert not Path('/run/docker.sock').exists() and not Path('/var/run/docker.sock').exists()
assert not Path('/root').exists() and not Path('/proc').exists()
results={}
for key,f in [('edit',lambda:p.write_text('change')),('new',lambda:p.with_name('new').touch()),('delete',p.unlink),('rename',lambda:p.rename('/task/other'))]:
 try:f()
 except OSError as e:
  assert e.errno in (errno.EROFS,errno.EACCES)
  results[key]=errno.errorcode[e.errno]
 else:raise AssertionError(key)
print(json.dumps(results))
"""
with tempfile.TemporaryDirectory(dir=root) as tmp:
    p = Path(tmp) / "input"
    p.write_text("fixture")
    cmd = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--ro-bind",
        tmp,
        "/task",
        "--chdir",
        "/task",
        "/usr/bin/python3",
        "-IB",
        "-c",
        script,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
    assert p.read_text() == "fixture" and list(Path(tmp).iterdir()) == [p]
    row = {
        "status": "passed" if r.returncode == 0 else "blocked",
        "checks": json.loads(r.stdout) if not r.returncode else None,
        "error": r.stderr,
        "native_worker": False,
    }
    (root / "result.json").write_text(json.dumps(row, indent=2))
    print(row)
    raise SystemExit(r.returncode)
