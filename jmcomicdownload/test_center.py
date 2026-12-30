"""Offline integration tests. Only network responses are substituted."""
from functools import partial
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from .engine import Center, FORMATS, Paused, jm_client, parse_ids, run_job
from .exports import make_zip
import jmcomic as jm


def wait_for(center, job, state):
    deadline = monotonic() + 20
    while monotonic() < deadline:
        center.tick()
        if job.state == state:
            return
        if job.state == "failed":
            raise AssertionError(f"unexpected job failure: {job.detail}")
        sleep(.01)
    raise AssertionError(f"expected {state}, got {job}")


class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / "本地 测试"
        self.db = Path(self.tmp.name) / "tasks.db"
        self.calls = []
        self.fail = None
        with patch.object(jm.JmApiClient, "after_init"):
            self.option, self.client = jm_client()
        self.client.get_album_detail = lambda aid: jm.JmAlbumDetail(
            aid, "99999", "彩色测试页", [("12", "2", "下"), ("11", "1", "上")],
            99, "", "", "", "", 0, [], [], [], [])
        self.client.get_photo_detail = lambda pid, *_: jm.JmPhotoDetail(
            pid, "测试章节", 1, int(pid) - 10, scramble_id="99999",
            page_arr=["01.png", "02.png"] if pid == "11" else ["03.png"],
            data_original_domain="example.invalid")
        self.client.get_jm_image = self.image_response
        self.runner = partial(run_job, factory=lambda: (self.option, self.client))
        self.center = Center(self.db, self.runner)
        self.addCleanup(lambda: self.center.db.close())

    def image_response(self, url):
        index = int(re.search(r"(\d+)\.png", url)[1])
        self.calls.append(index)
        if index == self.fail:
            raise OSError("simulated disconnect")
        out = BytesIO()
        Image.new("RGB", (index + 2, 70), ["red", "lime", "blue"][index-1]).save(out, "PNG")
        return jm.JmImageResp(SimpleNamespace(content=out.getvalue(), status_code=200, url=url))

    def add(self, formats):
        return self.center.add("JM0001", str(self.base), formats)[0][0]

    def test_formats(self):
        j = self.add(list(FORMATS))
        wait_for(self.center, j, "done")
        self.assertEqual((j.count, j.total, j.percent), (3, 3, 100))
        folder = Path(j.folder)
        self.assertEqual(len(list((folder / "原始图片").rglob("*.png"))), 3)
        with ZipFile(folder / "JM1.zip") as archive:
            self.assertEqual(archive.namelist(), ["0001-11/00001.png", "0001-11/00002.png",
                                                  "0002-12/00001.png"])
            self.assertIsNone(archive.testzip())
        data = (folder / "JM1.pdf").read_bytes()
        self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", data)), 3)
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        with Image.open(folder / "JM1.png") as png:
            self.assertEqual(png.size, (5, 210))
            self.assertEqual([png.getpixel((2, y)) for y in [0, 70, 140]],
                             [(255, 0, 0), (0, 255, 0), (0, 0, 255)])
            self.assertEqual(png.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(self.calls, [1, 2, 3])

    def test_duplicate_episode_sort(self):
        self.client.get_album_detail = lambda aid: jm.JmAlbumDetail(
            aid, "99999", "同序号章节", [("11", "1", "序"), ("12", "1", "上"), ("12", "1", "上")],
            99, "", "", "", "", 0, [], [], [], [])
        job = self.add(["images"])
        wait_for(self.center, job, "done")
        root = Path(job.folder) / "原始图片"
        self.assertEqual(job.total, 3)
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["0001-11", "0002-12"])

    def test_zip_png_conversion(self):
        chapter = self.base / "0001-11"
        chapter.mkdir(parents=True)
        pages = [chapter / name for name in ("00001.jpg", "00002.webp", "00003.png")]
        Image.new("RGB", (21, 13), "red").save(pages[0])
        Image.new("RGBA", (17, 6), (0, 180, 50, 128)).save(pages[1], lossless=True)
        Image.new("L", (8, 3), 55).save(pages[2])
        originals = [p.read_bytes() for p in pages]
        target = self.base / "test.zip"
        make_zip(target, pages, lambda i: None)
        with ZipFile(target) as archive:
            self.assertEqual(archive.namelist(), [f"0001-11/{p.stem}.png" for p in pages])
            self.assertIsNone(archive.testzip())
            for path, name in zip(pages, archive.namelist()):
                content = archive.read(name)
                self.assertTrue(content.startswith(b"\x89PNG\r\n\x1a\n"))
                with Image.open(BytesIO(content)) as result, Image.open(path) as original:
                    self.assertEqual(result.format, "PNG")
                    self.assertEqual(result.size, original.size)
                    self.assertEqual(result.convert("RGBA").tobytes(), original.convert("RGBA").tobytes())
        self.assertEqual([p.read_bytes() for p in pages], originals)

    def test_retry_after_restart(self):
        self.fail = 3
        j = self.add(["zip"])
        wait_for(self.center, j, "failed")
        self.assertIn("disconnect", j.detail)
        folder = Path(j.folder)
        self.assertFalse((folder / "JM1.zip").exists())
        self.assertFalse(list(folder.rglob("*.part.*")))
        (folder / ".pages/0001-11/00002.png").write_bytes(b"broken")
        self.center.close()
        self.center = Center(self.db, self.runner)
        j = self.center.jobs[j.key]
        self.assertEqual((j.state, j.count), ("failed", 2))
        self.fail = None
        self.center.action(j.key, "resume")
        wait_for(self.center, j, "done")
        self.assertEqual(self.calls, [1, 2, 3, 2, 3])
        self.assertEqual(list(folder.iterdir()), [folder / "JM1.zip"])
        self.center.action(j.key, "remove")
        self.assertTrue((folder / "JM1.zip").exists())
        self.assertNotEqual(self.add(["pdf"]).folder, str(folder))

    def test_pause(self):
        j = self.add(["images"])
        stop = Event()
        with self.assertRaises(Paused):
            self.runner(j, stop, lambda **x: stop.set() if x.get("count") == 1 else None)
        self.assertEqual(self.calls, [1])
        self.center.close()
        self.center = Center(self.db, self.runner)
        j = self.center.jobs[j.key]
        self.assertEqual(j.state, "paused")
        self.center.action(j.key, "resume")
        wait_for(self.center, j, "done")
        self.assertEqual(self.calls, [1, 2, 3])

    def test_batch(self):
        self.assertEqual(parse_ids("jm01，2  1\nhttps://example.invalid/zh/album/3/title"), ["1", "2", "3"])
        for token in ["0", "1/2", "  ", "../1", "https://example.invalid/photo/4"]:
            with self.assertRaises(ValueError):
                parse_ids(token)
        self.add(["png"])
        jobs, skipped = self.center.add("1,2,3", str(self.base), ["pdf"])
        self.assertEqual((len(jobs), skipped), (2, 1))
        self.center.action(jobs[0].key, "pause")
        wait_for(self.center, jobs[1], "done")
        self.assertEqual(jobs[0].state, "paused")

    def test_window(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from .ui import Window
        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))
        win = Window(self.center, self.base)
        win.show()
        app.processEvents()
        win.input.setPlainText("1,2")
        win.choices["pdf"].click()
        win.submit()
        self.assertEqual(len(win.rows), 2)
        win.bulk.click()
        self.assertTrue(all(j.state == "paused" for j in self.center.jobs.values()))
        win.bulk.click()
        win.timer.stop()
        end = monotonic() + 20
        while monotonic() < end and any(j.state != "done" for j in self.center.jobs.values()):
            win.poll()
            app.processEvents()
            sleep(.01)
        self.assertTrue(all(j.state == "done" for j in self.center.jobs.values()))
        win.search.setText("JM2")
        app.processEvents()
        self.assertEqual(sum(row.isVisible() for row in win.rows.values()), 1)
        win.tabs.button(3).click()
        self.assertTrue(win.empty.isVisible())
        win.close()

    def test_running_pause(self):
        started = Event()

        def block(job, stop, report):
            started.set()
            if stop.wait(3):
                raise Paused

        self.center.runner = block
        j = self.add(["images"])
        self.center.tick()
        self.assertTrue(started.wait(2))
        self.center.action(j.key, "pause")
        wait_for(self.center, j, "paused")
        self.center.runner = self.runner
        self.center.action(j.key, "resume")
        wait_for(self.center, j, "done")
        self.assertEqual(j.attempts, 2)

    def test_export_retry(self):
        j = self.add(["pdf"])

        def fail(target, pages, progress):
            target.write_bytes(b"partial")
            raise OSError("disk full")

        with patch.dict("jmcomicdownload.engine.WRITERS", {"pdf": fail}):
            wait_for(self.center, j, "failed")
        folder = Path(j.folder)
        self.assertEqual(list(folder.glob("*.pdf")), [])
        self.center.action(j.key, "resume")
        wait_for(self.center, j, "done")
        self.assertEqual(self.calls, [1, 2, 3])
        self.assertTrue((folder / "JM1.pdf").is_file())

    def test_client_retries(self):
        attempts = []

        def offline(url, **kwargs):
            attempts.append(url)
            raise ConnectionError("offline")

        with self.assertRaises(jm.RequestRetryAllFailException):
            self.client.request_with_retry(offline, "https://example.invalid/test")
        self.assertEqual(len(attempts), 3)

    def test_entrypoint(self):
        # Start the real event loop in isolation, including the single-instance lock.
        code = """
import sys
from unittest.mock import patch
from jmcomicdownload import app as entry
from PySide6.QtCore import QTimer
app_exec = entry.QApplication.exec
def short_run(app):
    assert any(w.isVisible() for w in app.topLevelWidgets())
    QTimer.singleShot(30, app.closeAllWindows)
    return app_exec()
with patch.object(entry.QStandardPaths, 'writableLocation', return_value=sys.argv[1]), \\
     patch.object(entry.QApplication, 'exec', short_run):
    sys.exit(entry.main())
"""
        subprocess.run([sys.executable, "-B", "-c", code, self.tmp.name], check=True,
                       env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=15)
        self.assertTrue((Path(self.tmp.name) / "history.sqlite3").exists())


if __name__ == "__main__":
    unittest.main()
