"""Run only against an explicitly provisioned test profile."""

import json
from pathlib import Path
import subprocess
import time
from performance import ROOT, db, exe, user, window, psutil, run
from PySide6.QtCore import QLockFile

assert (db / ".test-profile").is_file() and not (db / "center.lock").exists()
args = [str(exe), "--benchmark"]
lock = QLockFile(str(db / "center.lock"))
lock.setStaleLockTime(0)
assert lock.tryLock(0)
try:
    blocked = subprocess.run(args, timeout=20)
    assert blocked.returncode != 0
finally:
    lock.unlock()


def launch():
    log = db / "perf.log"
    log.unlink(missing_ok=True)
    p = subprocess.Popen(args, cwd=db)
    timeout = time.monotonic() + 40
    while time.monotonic() < timeout:
        if p.poll() is not None:
            raise RuntimeError("unexpected exit")
        if window(p.pid) and log.exists() and "ready " in log.read_text():
            return p
        time.sleep(0.05)
    p.kill()
    raise TimeoutError("startup")


def worker(p):
    processes = psutil.Process(p.pid).children(recursive=True)
    engine = [c for c in processes if c.name() == "python.exe"]
    assert len(engine) == 1
    for proc in [psutil.Process(p.pid), *engine]:
        assert not any(c.status == psutil.CONN_LISTEN for c in proc.net_connections())
    return engine[0]


p = launch()
try:
    first = worker(p)
    assert not lock.tryLock(0)
    others = [subprocess.Popen(args, cwd=db) for _ in range(4)]
    assert all(o.wait(timeout=20) == 0 for o in others)
    assert first == worker(p)
    installed = Path(first.exe()).resolve()
    print("verified worker", installed, db.resolve(), flush=True)
    user.PostMessageW(window(p.pid), 0x10, 0, 0)
    assert p.wait(20) == 0
    first.wait(5)
finally:
    if p.poll() is None:
        p.kill()
assert not (db / "center.lock").exists()
assert installed.is_relative_to((db / "runtime").resolve())
damaged = installed.with_name("app.zip")
assert damaged.is_file() and not damaged.is_symlink()
damaged.write_bytes(b"incomplete diagnostic fixture")
p = launch()
try:
    after = worker(p)
    assert Path(after.exe()).resolve() != installed
    assert (Path(after.exe()).parent / "app.zip").stat().st_size > 10000
finally:
    p.kill()
    p.wait(10)
after.wait(5)
assert not (db / "center.lock").exists()
print(
    "lock both ways, single worker, no listener, normal exit, runtime repair, crash containment OK"
)
recovery = json.dumps(run(False))
(ROOT / "build/crash.jsonl").write_text(recovery + "\n")
print(recovery)
