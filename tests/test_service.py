from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import json
import sqlite3
import sys
import unittest
from uuid import uuid4

from jmcomicdownload import test_center as fixtures
from jmcomicdownload.engine import Job, run_job
from jmcomicdownload.service import Service


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.downloads = self.root / "下载 空格"
        self.old = fixtures.OfflineTests()
        self.old.setUp()
        self.addCleanup(self.old.doCleanups)
        self.svc = None
        self.addCleanup(self.close)

    def close(self):
        if self.svc:
            self.svc.close()
        self.svc = None

    def start(self):
        def runner(job, stop, report, **kwargs):
            from copy import copy

            kwargs["factory"] = lambda: (self.old.option, copy(self.old.client))
            run_job(job, stop, report, **kwargs)

        self.svc = Service(self.root, str(self.downloads), runner, lambda p: p.unlink())
        return self.svc

    def request(self, method, **args):
        args.setdefault("requestId", uuid4().hex)
        return self.svc.request(method, args)

    def add(self, text="1", formats=None, **args):
        return self.request(
            "tasks.add",
            path=str(self.downloads),
            text=text,
            formats=formats or ["images"],
            **args,
        )["added"]

    def finish(self):
        deadline = monotonic() + 20
        while True:
            self.svc.tick()
            if not self.svc.running:
                break
            if monotonic() > deadline:
                raise TimeoutError()
            sleep(0.01)

    def test_migration_and_reopen(self):
        path = self.root / "history.sqlite3"
        db = sqlite3.connect(path)
        db.execute("create table tasks(id text primary key,data text not null)")
        states = ["running", "queued", "pausing", "failed", "done", "paused"]
        rows = [
            (
                str(i),
                json.dumps(
                    vars(
                        Job(
                            str(i),
                            str(i + 1),
                            str(self.downloads / str(i)),
                            ["zip"],
                            "2026",
                            state=s,
                            count=2,
                            total=5,
                            attempts=2,
                        )
                    )
                ),
            )
            for i, s in enumerate(states)
        ]
        db.executemany("insert into tasks values (?,?)", rows + [("bad", "{")])
        db.commit()
        db.close()
        svc = self.start()
        self.assertEqual(len(list((self.root / "backups").glob("*.sqlite3"))), 1)
        backup = sqlite3.connect(next((self.root / "backups").glob("*.sqlite3")))
        self.assertEqual(backup.execute("select * from tasks limit 6").fetchall(), rows)
        backup.close()
        self.assertEqual(svc.store.issues, 1)
        self.assertEqual(
            svc.listing({})["counts"],
            {"running": 0, "paused": 4, "failed": 1, "done": 1, "all": 6},
        )
        self.assertEqual(svc.store.get("2").count, 2)
        self.close()
        db = sqlite3.connect(path)
        job = Job(
            **json.loads(
                db.execute("SELECT data FROM tasks WHERE id='0'").fetchone()[0]
            )
        )
        job.title = "旧版回写"
        db.execute("update tasks set data=? where id=?", (json.dumps(vars(job)), "0"))
        db.commit()
        db.close()
        self.assertEqual(self.start().listing(dict(q="回写"))["total"], 1)

    def test_batch_and_idempotency(self):
        svc = self.start()
        a = self.add("01 jm1 2 https://example.invalid/album/3", requestId="batch")
        self.assertEqual(len(a), 3)
        self.assertEqual(
            a, self.add("01 jm1 2 https://example.invalid/album/3", requestId="batch")
        )
        self.assertEqual(self.add("1,2"), [])
        self.assertEqual(len(svc.listing({"limit": 2, "page": 1})["items"]), 1)
        self.request("tasks.action", op="pause", keys=a)
        self.assertEqual(svc.listing({})["counts"]["paused"], 3)
        self.request("tasks.action", op="resume", keys=a)
        self.finish()
        self.assertEqual(svc.listing({})["counts"]["done"], 3)
        self.assertTrue(svc.cover(a[0]).startswith("data:image/jpeg"))
        self.assertEqual(len(self.add("1")), 1)

    def test_formats_combinations(self):
        from zipfile import ZipFile
        from PIL import Image

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build/verify"))
        from pypdf import PdfReader

        svc = self.start()
        for bit in range(1, 16):
            formats = [
                f
                for i, f in enumerate(["images", "zip", "pdf", "png"])
                if bit & (1 << i)
            ]
            key = self.add(str(bit), formats)[0]
            self.finish()
            job = svc.store.get(key)
            self.assertEqual(job.state, "done", job.detail)
            path = Path(job.folder)
            if "images" in formats:
                self.assertEqual(len(list((path / "原始图片").rglob("*.png"))), 3)
            if "zip" in formats:
                with ZipFile(path / f"JM{bit}.zip") as z:
                    self.assertEqual(
                        z.namelist(),
                        ["0001-11/00001.png", "0001-11/00002.png", "0002-12/00001.png"],
                    )
                    self.assertIsNone(z.testzip())
                    for i, n in enumerate(z.namelist()):
                        self.assertTrue(z.read(n).startswith(b"\x89PNG\r\n\x1a\n"))
                        with Image.open(z.open(n)) as im:
                            self.assertEqual(im.size, (i + 3, 70))
            if "pdf" in formats:
                pdf = PdfReader(path / f"JM{bit}.pdf")
                self.assertEqual(
                    [float(p.mediabox.width) for p in pdf.pages], [2.25, 3, 3.75]
                )
                self.assertEqual(
                    [p.images[0].image.size for p in pdf.pages],
                    [(3, 70), (4, 70), (5, 70)],
                )
            if "png" in formats:
                with Image.open(path / f"JM{bit}.png") as im:
                    self.assertEqual(im.size, (5, 210))

    def test_failure_and_resume(self):
        svc = self.start()
        self.old.fail = 2
        key = self.add()[0]
        self.finish()
        self.assertEqual(svc.store.get(key).state, "failed")
        self.old.fail = None
        self.close()
        svc = self.start()
        self.request("tasks.action", op="retry", keys=[key])
        self.finish()
        self.assertEqual(svc.store.get(key).state, "done")
        self.assertEqual(svc.store.get(key).attempts, 2)

    def test_deletion(self):
        svc = self.start()
        keys = self.add("21 22 23 24")
        self.finish()
        dirs = [Path(svc.store.get(k).folder) for k in keys]
        for path in dirs:
            (path / "user.txt").write_text("mine")
        token = self.request("deletion.preview", keys=keys[:1])["token"]
        self.request("deletion.confirm", token=token)
        self.assertEqual(len(list(dirs[0].rglob("*.png"))), 3)
        token = self.request("deletion.preview", keys=keys[1:])["token"]
        next(dirs[-1].rglob("*.png")).write_bytes(b"changed")
        result = self.request("deletion.confirm", token=token, deleteFiles=True)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(len(result["ok"]), 2)
        self.assertTrue(all((d / "user.txt").exists() for d in dirs))
        self.assertFalse(list(dirs[1].rglob("*.png")))
        self.assertEqual(svc.listing({})["total"], 1)
        with self.assertRaises(ValueError):
            self.request("deletion.confirm", token=token, deleteFiles=True)

    def test_settings(self):
        svc = self.start()
        self.request("preferences.set", **{**svc.config, "tasks": 3, "tray": True})
        self.close()
        svc = self.start()
        self.assertEqual(svc.config["tasks"], 3)
        self.assertTrue(svc.config["tray"])
        with self.assertRaises(ValueError):
            self.request("preferences.set", **{**svc.config, "tasks": 500})

    def test_rollback_and_large_store(self):
        from unittest.mock import patch
        from jmcomicdownload.repository import Store

        path = self.root / "history.sqlite3"
        db = sqlite3.connect(path)
        db.execute("create table tasks(id text primary key,data text not null)")

        def row(n):
            job = Job(
                str(n),
                str(n + 1),
                str(self.downloads / str(n)),
                ["zip"],
                "2026",
                state="done",
                title=f"书名 {n}",
            )
            return job.key, json.dumps(vars(job))

        db.executemany("insert into tasks values (?,?)", (row(n) for n in range(50000)))
        db.commit()
        db.close()
        with patch.object(Store, "index", side_effect=OSError("simulated disk full")):
            with self.assertRaises(OSError):
                self.start()
        db = sqlite3.connect(path)
        self.assertFalse(
            db.execute("select 1 from sqlite_master where name='meta_v2'").fetchone()
        )
        self.assertEqual(db.execute("select count(*) from tasks").fetchone()[0], 50000)
        db.close()
        t = monotonic()
        svc = self.start()
        migrated = monotonic() - t
        self.assertTrue(
            all(
                r == row(n)
                for n, r in enumerate(
                    svc.db.execute("select id,data from tasks order by rowid")
                )
            )
        )
        self.close()
        t = monotonic()
        svc = self.start()
        opened = monotonic() - t
        t = monotonic()
        with patch.object(json, "loads", wraps=json.loads) as read:
            page = svc.listing(dict(view="history"))
            self.assertEqual(read.call_count, 50)
        self.assertEqual(page["total"], 50000)
        self.assertEqual(page["items"][0]["key"], "49999")
        print(
            f"50k migration {migrated:.3f}s, reopen {opened:.3f}s, history first page {monotonic() - t:.3f}s"
        )
        self.assertEqual(
            svc.listing(dict(view="history", page=999))["items"][-1]["key"], "0"
        )
        self.assertEqual(svc.listing(dict(q="书名 49999"))["total"], 1)

    def test_concurrency_and_rate(self):
        from threading import Lock
        from collections import deque
        from unittest.mock import patch

        svc = self.start()
        self.request("preferences.set", **{**svc.config, "images": 2, "tasks": 3})
        active = peak = 0
        guard = Lock()

        def image(url):
            nonlocal active, peak
            with guard:
                active += 1
                peak = max(peak, active)
            try:
                sleep(0.12 if "01.png" in url else 0.04)
                return self.old.image_response(url)
            finally:
                with guard:
                    active -= 1

        self.old.client.get_jm_image = image
        keys = self.add("4 5 6 7", ["zip"])
        svc.tick()
        self.assertEqual(len(svc.running), 3)
        self.finish()
        self.assertEqual(peak, 2)
        self.assertEqual(svc.listing({})["counts"]["done"], 4)
        svc.rates[keys[0]] = (0, deque([(1, 500), (4, 100), (5, 150)]))
        with patch("jmcomicdownload.service.monotonic", return_value=7):
            self.assertEqual(svc.speed(keys[0]), 50)
            self.assertIsNone(svc.speed(keys[1]))
        svc.request("cache.clear", {})
        self.assertFalse(svc.cover(keys[0], True))
        self.assertTrue(svc.cover(keys[0]).startswith("data:image/jpeg"))
        self.assertEqual(svc.cover(keys[0], True), svc.cover(keys[0]))

    def test_recycle_failure_keeps_record(self):
        svc = self.start()
        (key,) = self.add()
        self.finish()

        def denied(path):
            raise PermissionError("test refusal")

        svc.trash = denied
        token = self.request("deletion.preview", keys=[key])["token"]
        result = self.request(
            "deletion.confirm", token=token, deleteFiles=True, requestId="replay"
        )
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(
            result,
            self.request(
                "deletion.confirm", token=token, deleteFiles=True, requestId="replay"
            ),
        )
        self.assertEqual(len(svc.file_plan(svc.store.get(key))[0]), 3)
        with self.assertRaises(ValueError):
            self.request(
                "deletion.confirm", token=token, deleteFiles=False, requestId="replay"
            )

    def test_active_batch_pause_and_restart(self):
        from threading import Event

        svc = self.start()
        self.request("preferences.set", **{**svc.config, "tasks": 2, "images": 1})
        entered = Event()
        release = Event()

        def blocked(url):
            entered.set()
            if not release.wait(5):
                raise TimeoutError()
            return self.old.image_response(url)

        self.old.client.get_jm_image = blocked
        keys = self.add("21 22 23")
        svc.tick()
        try:
            self.assertTrue(entered.wait(2))
            result = self.request("tasks.action", op="pause", view="all")
            self.assertEqual(result["processed"], 3)
            self.assertEqual(svc.store.get(keys[0]).state, "pausing")
            self.assertEqual(svc.store.get(keys[-1]).state, "paused")
        finally:
            release.set()
        self.finish()
        self.assertEqual(svc.listing({})["counts"]["paused"], 3)
        self.close()
        self.old.client.get_jm_image = self.old.image_response
        svc = self.start()
        self.request("tasks.action", op="resume", view="paused")
        self.finish()
        self.assertEqual(svc.listing({})["counts"]["done"], 3)
        self.assertEqual(len(self.old.calls), 9)

    def test_pausing_during_export(self):
        from threading import Event
        from unittest.mock import patch

        svc = self.start()
        (key,) = self.add("25", ["zip"])
        entered = Event()
        release = Event()

        def delayed(target, pages, progress):
            target.write_bytes(b"unfinished")
            entered.set()
            release.wait(4)
            progress(0)

        with patch.dict("jmcomicdownload.engine.WRITERS", {"zip": delayed}):
            svc.tick()
            try:
                self.assertTrue(entered.wait(3))
                self.request("tasks.action", keys=[key], op="pause")
            finally:
                release.set()
            self.finish()
        job = svc.store.get(key)
        self.assertEqual(job.state, "paused")
        self.assertFalse(list(Path(job.folder).rglob("*.zip")))
        self.request("tasks.action", keys=[key], op="resume")
        self.finish()
        self.assertEqual(len(self.old.calls), 3)
        self.assertEqual(svc.store.get(key).state, "done")
        self.assertTrue((Path(job.folder) / "JM25.zip").is_file())

    def test_legacy_and_mixed_delete(self):
        svc = self.start()
        a, b = self.add("31 32")
        self.finish()
        path = Path(svc.store.get(a).folder)
        self.close()
        # A legacy write invalidates previous automatic ownership.
        db = sqlite3.connect(self.root / "history.sqlite3")
        db.execute("update tasks set data=data where id=?", (a,))
        db.commit()
        db.close()
        svc = self.start()
        info = self.request("deletion.preview", keys=[a, b])
        self.assertTrue(info["items"][0]["legacy"])
        self.assertEqual(info["items"][0]["files"], 3)
        result = self.request("deletion.confirm", token=info["token"], deleteFiles=True)
        self.assertEqual(result["ok"], [a, b])
        self.assertFalse(result["errors"])
        self.assertFalse(list(path.rglob("*.png")))
        self.assertEqual(svc.listing({})["total"], 0)

    def legacy_job(self, formats, state="done", name="JM314159"):
        folder = self.downloads / name
        folder.mkdir(parents=True)
        job = Job(
            "legacy", "314159", str(folder), formats, "2026", state=state, total=60
        )
        with sqlite3.connect(self.root / "history.sqlite3") as db:
            db.execute("CREATE TABLE tasks(id TEXT PRIMARY KEY,data TEXT NOT NULL)")
            db.execute(
                "INSERT INTO tasks VALUES(?,?)", (job.key, json.dumps(vars(job)))
            )
        db.close()
        self.start()
        return folder

    def test_legacy_zip_requires_fresh_confirmation(self):
        folder = self.legacy_job(["zip"])
        target = folder / "JM314159.zip"
        target.write_bytes(b"download")
        others = [
            "JM314159.pdf",
            "JM314159.png",
            "JM314159-copy.zip",
            "JM123.zip",
            "notes.txt",
        ]
        for name in others:
            (folder / name).write_bytes(b"keep")
        info = self.request("deletion.preview", keys=["legacy"], includeFiles=False)
        self.assertEqual(info["items"][0]["sample"], [])
        result = self.request("deletion.confirm", token=info["token"], deleteFiles=True)
        self.assertFalse(result["ok"])
        self.assertTrue(target.exists())
        info = self.request("deletion.preview", keys=["legacy"])
        self.assertEqual(info["items"][0]["sample"], [target.name])
        result = self.request(
            "deletion.confirm",
            token=info["token"],
            deleteFiles=True,
        )
        self.assertEqual(result["ok"], ["legacy"])
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(others))

    def test_legacy_file_list_and_replacement(self):
        folder = self.legacy_job(["images", "pdf", "png"], name="JM314159 (2)")
        chapter = folder / "原始图片" / "0001-100"
        chapter.mkdir(parents=True)
        for i in range(1, 61):
            (chapter / f"{i:05d}.webp").write_bytes(b"old")
        for fmt in ("pdf", "png"):
            (folder / f"JM314159.{fmt}").write_bytes(b"original")
        for name in ("00000.png", "00061.png", "other.jpg", "00001.png.bak"):
            (chapter / name).write_bytes(b"keep")
        info = self.request("deletion.preview", keys=["legacy"])
        item = info["items"][0]
        self.assertEqual(item["files"], 62)
        self.assertEqual(len(item["sample"]), 5)
        names = item["sample"]
        for offset in (5, 55):
            names += self.request(
                "deletion.files", token=info["token"], key="legacy", offset=offset
            )
        self.assertEqual(len(set(names)), 62)
        self.assertIn("JM314159.pdf", names)
        self.assertIn("JM314159.png", names)
        (chapter / "00060.webp").write_bytes(b"new")
        result = self.request(
            "deletion.confirm",
            token=info["token"],
            deleteFiles=True,
        )
        self.assertTrue(result["errors"])
        self.assertTrue(all((folder / name).exists() for name in names))
        self.assertEqual(self.svc.store.get("legacy").state, "done")
        with self.assertRaises(ValueError):
            self.request("deletion.files", token=info["token"], key="legacy", offset=0)

    def test_legacy_no_match_and_hardlink(self):
        folder = self.legacy_job(["zip"])
        unrelated = folder / "my.zip"
        unrelated.write_bytes(b"mine")
        for linked in (False, True):
            if linked:
                (folder / "JM314159.zip").hardlink_to(unrelated)
            info = self.request("deletion.preview", keys=["legacy"])
            self.assertIsNone(info["items"][0]["files"])
            self.assertTrue(info["items"][0]["warning"])
            result = self.request(
                "deletion.confirm",
                token=info["token"],
                deleteFiles=True,
            )
            self.assertFalse(result["ok"])
            self.assertEqual(unrelated.read_bytes(), b"mine")
        info = self.request("deletion.preview", keys=["legacy"], includeFiles=False)
        self.assertEqual(
            self.request("deletion.confirm", token=info["token"])["ok"], ["legacy"]
        )
        self.assertTrue((folder / "JM314159.zip").exists())

    def test_legacy_cache_changed_scope(self):
        folder = self.legacy_job(["zip"], state="paused")
        chapter = folder / ".pages" / "0001-123"
        chapter.mkdir(parents=True)
        page = chapter / "00001.jpg"
        page.write_bytes(b"one")
        info = self.request("deletion.preview", keys=["legacy"])
        self.assertEqual(info["items"][0]["sample"], [str(page.relative_to(folder))])
        (chapter / "00002.png").write_bytes(b"two")
        result = self.request(
            "deletion.confirm",
            token=info["token"],
            deleteFiles=True,
        )
        self.assertFalse(result["ok"])
        self.assertTrue(page.exists())

    def test_animated_zip(self):
        from PIL import Image
        from zipfile import ZipFile
        from jmcomicdownload.exports import make_zip

        source = self.root / "animated.gif"
        with (
            Image.new("RGB", (41, 19), "red") as first,
            Image.new("RGB", (41, 19), "blue") as last,
        ):
            first.save(source, save_all=True, append_images=[last])
        before = source.read_bytes()
        target = self.root / "pages.zip"
        make_zip(target, [source], lambda i: None)
        with ZipFile(target) as book:
            with Image.open(book.open(book.namelist()[0])) as image:
                self.assertEqual((image.format, image.size), ("PNG", (41, 19)))
                self.assertEqual(image.convert("RGB").getpixel((3, 5)), (255, 0, 0))
        self.assertEqual(before, source.read_bytes())
