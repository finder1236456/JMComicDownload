"""Exercise the regular release window against a disposable 1.0 database."""

import ctypes as c
import os
import json
import sqlite3
import subprocess
import tempfile
import shutil
import time
from pathlib import Path
from zipfile import ZipFile
from PIL import Image
from performance import ROOT, exe, psutil, user

with tempfile.TemporaryDirectory(prefix="独立 桌面-", dir=ROOT / "build") as tmp:
    profile = Path(tmp)
    program = profile / exe.name
    shutil.copyfile(exe, program)
    db = profile / "JMComicCenter"
    db.mkdir()
    path = db / "history.sqlite3"
    files = profile / "下载"
    files.mkdir()
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE tasks(id TEXT PRIMARY KEY,data TEXT NOT NULL)")
    for i in range(3):
        folder = files / f"JM{100 + i}"
        page = folder / "原始图片" / "0001-11" / "00001.png"
        page.parent.mkdir(parents=True)
        Image.new("RGB", (80, 120), "teal").save(page)
        if i == 2:
            archive = folder / "JM102.zip"
            with ZipFile(archive, "w") as book:
                book.write(page, "0001-11/00001.png")
            fixture = folder / "保留.txt"
            fixture.write_bytes(b"preserve")
        task = dict(
            key=f"legacy{i}",
            aid=str(100 + i),
            folder=str(folder),
            formats=["zip"] if i == 2 else ["images"],
            created="2026",
            state="done",
            title=f"测试书目{i}",
            count=1,
            total=3,
        )
        conn.execute("INSERT INTO tasks VALUES(?,?)", (task["key"], json.dumps(task)))
    conn.commit()
    conn.close()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("PYTHON", "NPM", "NODE", "CARGO", "RUST", "VIRTUAL_ENV")
        )
    }
    env.update(LOCALAPPDATA=tmp, PATH=os.environ["SystemRoot"] + "\\System32")
    p = subprocess.Popen([program], cwd=tmp, env=env)
    hwnd = None
    children = []
    try:
        for _ in range(400):
            results = []

            @c.WINFUNCTYPE(c.c_bool, c.c_void_p, c.c_void_p)
            def collect(handle, _):
                actual = c.c_uint()
                user.GetWindowThreadProcessId(handle, c.byref(actual))
                if actual.value == p.pid and user.IsWindowVisible(handle):
                    title = c.create_unicode_buffer(512)
                    user.GetWindowTextW(c.c_void_p(handle), title, 512)
                    results.append((handle, title.value))
                return True

            user.EnumWindows(collect, 0)
            if results:
                hwnd = results[0][0]
            if _ == 100:
                print(
                    "windows",
                    ascii(results),
                    "db",
                    list(f.name for f in db.iterdir()),
                    flush=True,
                )
            if hwnd and (db / "backups").is_dir():
                break
            assert p.poll() is None
            time.sleep(0.05)
        else:
            raise TimeoutError("isolated migration")
        children = psutil.Process(p.pid).children(recursive=True)
        (engine,) = [c for c in children if c.name() == "python.exe"]
        assert Path(engine.exe()).resolve().is_relative_to(db.resolve())
        command = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(ROOT / "tests/desktop.ps1"),
            str(hwnd),
        ]

        def interact(scenario):
            result = subprocess.run(
                command + [scenario],
                check=False,
                capture_output=True,
                timeout=75,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode:
                raise RuntimeError(
                    (result.stdout + result.stderr).decode("utf-8", "replace")
                )
            print(scenario, "OK", flush=True)

        assert user.SetWindowPos(c.c_void_p(hwnd), None, 0, 0, 820, 560, 0x16)
        covers = db / "covers"
        assert not list(covers.glob("*.jpg"))
        interact("Covers")
        for _ in range(200):
            if len(list(covers.glob("*.jpg"))) == 3:
                break
            time.sleep(0.1)
        else:
            raise TimeoutError("Missing cover thumbnails")
        interact("HideCovers")
        for cover in covers.glob("*.jpg"):
            with Image.open(cover) as img:
                img.verify()
        interact("Delete")
        assert not archive.exists()
        assert fixture.read_bytes() == b"preserve" and page.is_file()
        assert (files / "JM101" / "原始图片" / "0001-11" / "00001.png").is_file()
        user.ShowWindow(c.c_void_p(hwnd), 3)
        assert user.IsZoomed(c.c_void_p(hwnd))
        user.ShowWindow(c.c_void_p(hwnd), 9)
        assert not user.IsZoomed(c.c_void_p(hwnd))
        engine.kill()
        engine.wait(5)
        interact("Reconnect")
        host = psutil.Process(p.pid)
        children = host.children(recursive=True)
        (restarted,) = [c for c in children if c.name() == "python.exe"]
        assert restarted != engine

        def memory():
            return round(
                sum(
                    c.memory_info().private
                    for c in [host, *host.children(recursive=True)]
                )
                / 1048576,
                1,
            )

        before = memory()
        interact("Dialogs")
        print("private MiB before and after 30 dialogs", before, memory(), flush=True)
        interact("Tray")
        user.PostMessageW(hwnd, 0x10, 0, 0)
        for _ in range(60):
            if p.poll() is not None or not user.IsWindowVisible(hwnd):
                break
            time.sleep(0.05)
        assert p.poll() is None and not user.IsWindowVisible(hwnd)
        subprocess.run([program], cwd=tmp, env=env, check=True, timeout=10)
        for _ in range(60):
            if user.IsWindowVisible(hwnd):
                break
            time.sleep(0.05)
        assert user.IsWindowVisible(hwnd) and restarted.is_running()
        interact("Tray")
    finally:
        if not children:
            children = psutil.Process(p.pid).children(recursive=True)
        if hwnd:
            user.PostMessageW(hwnd, 0x10, 0, 0)
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            for child in children:
                child.wait(5)
            raise
        for child in children:
            child.wait(5)
    for delay in (5, 25):
        time.sleep(delay)
        assert not any(child.is_running() for child in children)
        assert not host.is_running()
    assert p.returncode == 0
    assert fixture.read_bytes() == b"preserve"
    for file, count in [(path, 0), (next((db / "backups").glob("*.sqlite3")), 3)]:
        conn = sqlite3.connect(file)
        assert conn.execute("select count(*) from tasks").fetchone()[0] == count
        conn.close()
    print(
        "normal mode: isolated single file, legacy migration, detail and batch deletion, original file and backup preserved, normal exit OK"
    )
