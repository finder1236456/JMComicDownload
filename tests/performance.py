"""Windows release benchmark. Only the isolated --benchmark profile is used."""

import ctypes as c
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "build/verify"))
import psutil

db = Path(os.environ["LOCALAPPDATA"]) / "JMComicDownload-Benchmark"
exe = ROOT / "build/candidate/JMComicDownload.exe"
user = c.windll.user32
user.FindWindowW.restype = c.c_void_p
user.IsWindowVisible.argtypes = [c.c_void_p]
user.PostMessageW.argtypes = [c.c_void_p, c.c_uint, c.c_size_t, c.c_ssize_t]
user.GetWindowThreadProcessId.argtypes = [c.c_void_p, c.POINTER(c.c_uint)]
clock = time.perf_counter


def clean():
    if db.exists():
        assert (
            (db / ".test-profile").is_file()
            and not db.is_symlink()
            and not db.is_junction()
        )
        assert not (db / "center.lock").exists()
        shutil.rmtree(db)
    db.mkdir()
    (db / ".test-profile").touch()


def window(pid):
    hwnd = user.FindWindowW(None, "JMComicDownload · Benchmark")
    if not hwnd:
        hwnd = user.FindWindowW(None, "JMComicDownload")
    actual = c.c_uint()
    if hwnd and user.IsWindowVisible(hwnd):
        user.GetWindowThreadProcessId(hwnd, c.byref(actual))
        if actual.value == pid:
            cloaked = c.c_uint()
            status = c.windll.dwmapi.DwmGetWindowAttribute(
                c.c_void_p(hwnd), 14, c.byref(cloaked), c.sizeof(cloaked)
            )
            if status == 0 and not cloaked.value:
                return hwnd


def run(cold=False, idle=0):
    if cold:
        clean()
    assert (db / ".test-profile").exists()
    log = db / "perf.log"
    log.unlink(missing_ok=True)
    error = db / "worker-error.txt"
    error.unlink(missing_ok=True)
    env = dict(os.environ, PATH=os.environ["SystemRoot"] + "\\System32")
    for key in list(env):
        if key.upper().startswith(
            ("PYTHON", "NPM", "NODE", "CARGO", "RUST", "VIRTUAL_ENV")
        ):
            del env[key]
    t0 = clock()
    proc = subprocess.Popen([exe, "--benchmark"], cwd=db, env=env)
    host = psutil.Process(proc.pid)
    times = {}
    hwnd = None
    children = []
    try:
        while clock() - t0 < 45:
            if not hwnd:
                hwnd = window(proc.pid)
                if hwnd:
                    times["visible"] = round((clock() - t0) * 1000, 2)
            if log.is_file():
                for line in log.read_text().splitlines():
                    if len(line.split()) == 2:
                        name, t = line.split()
                        times[name] = round((float(t) - t0) * 1000, 2)
            if hwnd and "ready" in times and "input" in times:
                break
            if error.exists():
                raise RuntimeError(error.read_text(encoding="utf8"))
            if proc.poll() is not None:
                raise RuntimeError((proc.returncode, times))
            time.sleep(0.004)
        else:
            raise RuntimeError(("Timeout", times, hwnd))
        children = host.children(recursive=True)
        assert sum(p.name() == "python.exe" for p in children) == 1
        for step in range(idle + 1):
            mem = []
            for child in [host, *host.children(recursive=True)]:
                try:
                    info = child.memory_info()
                    mem.append((child.name(), info.private, info.rss))
                except psutil.NoSuchProcess:
                    pass
            if step in [0, idle]:
                times[f"memory_{step}s"] = [
                    round(sum(m[i] for m in mem) / 1048576, 1) for i in [1, 2]
                ]
                times[f"by_process_{step}s"] = {
                    k: [
                        round(sum(m[i] for m in mem if m[0] == k) / 1048576, 1)
                        for i in [1, 2]
                    ]
                    for k in {m[0] for m in mem}
                }
            if step < idle:
                time.sleep(1)
        times["firstContent"] = max(times["visible"], times["paint"])
        times["complete"] = max(times["firstContent"], times["input"], times["ready"])
        times["cold"] = cold
    finally:
        tclose = clock()
        if hwnd:
            user.PostMessageW(hwnd, 0x10, 0, 0)
        try:
            proc.wait(10)
            times["hostExit"] = round((clock() - tclose) * 1000, 2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise RuntimeError("exit timeout")
    for child in children:
        try:
            child.wait(5)
        except psutil.TimeoutExpired:
            raise RuntimeError(("residual", child.pid))
    assert proc.returncode == 0, proc.returncode
    times["treeExit"] = round((clock() - tclose) * 1000, 2)
    return times


if __name__ == "__main__":
    first, warm = int(sys.argv[1]), int(sys.argv[2])
    report = ROOT / "build" / (sys.argv[3] + ".jsonl")
    with report.open("w", encoding="utf8") as out:
        for i in range(first + warm):
            sample = run(
                i < first,
                int(sys.argv[4]) if len(sys.argv) > 4 and i == first + warm - 1 else 0,
            )
            print(sample, flush=True)
            print(json.dumps(sample), file=out, flush=True)
