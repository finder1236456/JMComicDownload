"""Shared JM engine and the legacy 1.x single-threaded Center adapter."""

from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
from queue import Empty, SimpleQueue
import re
import sqlite3
from threading import Event, Thread
from uuid import uuid4

from .exports import WRITERS, atomic_file

FORMATS = {"images": "原始图片", "zip": "ZIP", "pdf": "PDF", "png": "长图 PNG"}
STATES = {
    "queued": "等待中",
    "running": "进行中",
    "pausing": "暂停中",
    "paused": "已暂停",
    "failed": "失败",
    "done": "已完成",
}
ACTIVE = {"queued", "running", "pausing"}


def parse_ids(text):
    ids = {}
    for token in re.split(r"[\s,，、;；]+", text.strip()):
        if not token:
            continue
        pattern = (
            r"https?://[^/?#]+/(?:[^/?#]+/)*album/([0-9]{1,15})(?:[/?#].*)?"
            if "://" in token
            else r"(?:jm)?([0-9]{1,15})"
        )
        match = re.fullmatch(pattern, token, re.I)
        if not match or not int(match[1]):
            raise ValueError(
                f"无法识别「{token[:60]}」，请输入作品编号或 /album/ 链接。"
            )
        ids[str(int(match[1]))] = None
    if not ids:
        raise ValueError("请先输入至少一个作品编号。")
    return list(ids)


@dataclass
class Job:
    key: str
    aid: str
    folder: str
    formats: list[str]
    created: str
    state: str = "queued"
    title: str = ""
    detail: str = ""
    percent: int = 0
    count: int = 0
    total: int = 0
    attempts: int = 0


class Paused(Exception):
    pass


def valid_page(path):
    from PIL import Image

    if not path.is_file():
        return False
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            image.load()
        return True
    except (OSError, ValueError, SyntaxError, EOFError):
        return False


def jm_client(retries=2, timeout=25):
    from jmcomic import JmOption

    option = JmOption.construct({"log": False, "client": {"retry_times": retries}})
    return option, option.build_jm_client(timeout=timeout)


def run_job(
    job,
    stop,
    report,
    factory=jm_client,
    *,
    slots=None,
    workers=1,
    received=None,
    produced=None,
    cover=None,
    export_gate=None,
):
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    from contextlib import nullcontext
    from threading import local

    thread_data = local()
    cancelled = Event()

    def check():
        if stop.is_set() or cancelled.is_set():
            raise Paused

    check()
    root = Path(job.folder)
    root.mkdir(parents=True, exist_ok=True)
    original = "images" in job.formats
    source = root / ("原始图片" if original else ".pages")
    option, client = factory()
    album = client.get_album_detail(job.aid)
    report(title=album.name)
    # Preflight chapters so the denominator is the actual number of downloadable pages.
    items = []
    # Avoid the source library's process-wide unbounded getindex caches in a long-lived UI.
    for n in range(1, len(album) + 1):
        check()
        photo = album.create_photo_detail(n - 1)
        report(detail=f"读取章节  {n} / {len(album)}")
        client.check_photo(photo)
        if not len(photo) or not re.fullmatch(r"[0-9]+", str(photo.id)):
            raise ValueError(f"第 {n} 章的页面信息不完整")
        directory = source / f"{n:04d}-{photo.id}"
        for number in range(1, len(photo) + 1):
            image = photo.create_image_detail(number - 1)
            ext = image.img_file_suffix.lower()
            if ext not in {".jpg", ".jpeg", ".webp", ".png", ".gif", ".avif", ".bmp"}:
                raise ValueError(f"不支持的图片后缀 {ext[:20]}")
            items.append((image, directory / f"{number:05d}{ext}"))
    total = len(items)
    if not total:
        raise ValueError("没有找到可下载的图片")
    outputs = [fmt for fmt in job.formats if fmt in WRITERS]
    weight = 80 if outputs else 100
    pages = [path for _, path in items]
    report(count=0, total=total, percent=0, detail="检查已有图片")

    def download(i):
        image, path = items[i]
        with slots or nullcontext():
            check()
            for parent in (root, source, path.parent, path):
                if parent.is_symlink() or parent.is_junction():
                    raise ValueError("检测到下载目录链接，请检查保存位置")
            if valid_page(path):
                return True
            if not hasattr(thread_data, "pair"):
                thread_data.pair = factory() if workers > 1 else (option, client)
                if received:
                    api = thread_data.pair[1]
                    get = api.get_jm_image

                    def observed(*args, **kwargs):
                        response = get(*args, **kwargs)
                        if response.is_success:
                            received(len(response.content))
                        return response

                    api.get_jm_image = observed
            opt, api = thread_data.pair
            path.parent.mkdir(parents=True, exist_ok=True)
            with atomic_file(path) as temp:
                api.download_by_image_detail(
                    image,
                    str(temp),
                    decode_image=opt.decide_download_image_decode(image),
                )
                if not valid_page(temp):
                    raise ValueError(f"第 {i + 1} 页文件损坏，请重试")
            if produced:
                produced(path)
            return False

    # Keep at most workers in flight, independent of the album length.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {}
        sent = completed = 0
        try:
            while completed < total:
                check()
                while sent < total and len(pending) < workers:
                    pending[pool.submit(download, sent)] = sent
                    sent += 1
                for future in wait(pending, return_when=FIRST_COMPLETED).done:
                    index = pending.pop(future)
                    cached = future.result()
                    if index == 0 and cover:
                        cover(pages[0])
                    completed += 1
                    report(
                        count=completed,
                        percent=min(99, weight * completed // total),
                        detail="已校验本地图片" if cached else "下载图片",
                    )
        finally:
            cancelled.set()
            for future in pending:
                future.cancel()
    cancelled.clear()

    for index, fmt in enumerate(outputs):

        def progress(i):
            check()
            percent = weight + int((100 - weight) * (index + i / total) / len(outputs))
            report(detail=f"导出 {FORMATS[fmt]}  {i + 1} / {total}", percent=percent)

        progress(0)
        target = root / f"JM{job.aid}.{fmt}"
        with export_gate or nullcontext(), atomic_file(target) as temp:
            check()
            WRITERS[fmt](temp, pages, progress)
            check()
        if produced:
            produced(target)

    # Never delete a whole directory. Remove only pages used for this successful export.
    if not original:
        for path in pages:
            path.unlink(missing_ok=True)
        for directory in {path.parent for path in pages}:
            if not any(directory.iterdir()):
                directory.rmdir()
        if not any(source.iterdir()):
            source.rmdir()


class Center:
    def __init__(self, database, runner=run_job):
        self.db = sqlite3.connect(database)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, data TEXT NOT NULL)"
        )
        self.jobs = {}
        self.runner = runner
        self.events = SimpleQueue()
        self.worker = None
        self.stop = Event()
        for (data,) in self.db.execute(
            "SELECT data FROM tasks ORDER BY rowid"
        ).fetchall():
            job = Job(**json.loads(data))
            self.jobs[job.key] = job
            if job.state in ACTIVE:
                job.state, job.detail = "paused", "上次下载未结束，点击继续"
                self.save(job)

    def save(self, job):
        with self.db:
            self.db.execute(
                "INSERT INTO tasks VALUES (?, ?) ON CONFLICT(id) "
                "DO UPDATE SET data=excluded.data",
                (job.key, json.dumps(asdict(job), ensure_ascii=False)),
            )

    def add(self, text, location, formats):
        ids = parse_ids(text)
        if not formats or not set(formats).issubset(FORMATS):
            raise ValueError("请至少选择一种导出格式。")
        base = Path(location.strip().strip('"')).expanduser()
        if not base.is_absolute():
            raise ValueError("请选择完整的保存路径。")
        base = base.resolve()
        base.mkdir(parents=True, exist_ok=True)
        pending = {
            j.aid
            for j in self.jobs.values()
            if j.state in ACTIVE | {"paused", "failed"}
            and Path(j.folder).parent == base
        }
        added = []
        for aid in ids:
            if aid in pending:
                continue
            # Reserve an independent folder even when history was cleared.
            folder = base / f"JM{aid}"
            suffix = 1
            while True:
                try:
                    folder.mkdir()
                    break
                except FileExistsError:
                    suffix += 1
                    folder = base / f"JM{aid} ({suffix})"
            job = Job(
                uuid4().hex,
                aid,
                str(folder),
                list(formats),
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            )
            self.save(job)
            self.jobs[job.key] = job
            added.append(job)
        return added, len(ids) - len(added)

    def action(self, key, op):
        job = self.jobs[key]
        if op == "pause" and job.state == "running":
            self.stop.set()
            job.state, job.detail = "pausing", "等待当前操作结束"
        elif op == "pause" and job.state == "queued":
            job.state, job.detail = "paused", ""
        elif op == "resume" and job.state in {"failed", "paused"}:
            job.state, job.detail = "queued", "等待继续"
        elif op == "remove" and job.state not in ACTIVE:
            with self.db:
                self.db.execute("DELETE FROM tasks WHERE id=?", (key,))
            del self.jobs[key]
            return
        self.save(job)

    def _work(self, job):
        def report(**changes):
            self.events.put((job.key, changes))

        try:
            self.runner(job, self.stop, report)
        except Paused:
            report(state="paused", detail="已保留下载进度")
        except Exception as error:
            if self.stop.is_set():
                report(state="paused", detail="已保留下载进度")
            else:
                report(state="failed", detail=f"{type(error).__name__}  {error}"[:1200])
        else:
            report(state="done", percent=100, detail="")

    def tick(self):
        """Drain coalesced changes on the GUI thread, then start the next queued task."""
        changed = set()
        while True:
            try:
                key, updates = self.events.get_nowait()
            except Empty:
                break
            job = self.jobs[key]
            if job.state == "pausing" and "state" not in updates:
                updates.pop("detail", None)
            vars(job).update(updates)
            changed.add(key)
        for key in changed:
            self.save(self.jobs[key])
        if not any(j.state in {"running", "pausing"} for j in self.jobs.values()):
            for job in self.jobs.values():
                if job.state == "queued":
                    self.stop.clear()
                    job.state, job.detail = "running", "读取作品信息"
                    job.attempts += 1
                    self.save(job)
                    self.worker = Thread(target=self._work, args=(job,), daemon=True)
                    self.worker.start()
                    changed.add(job.key)
                    break
        return changed

    def close(self):
        self.stop.set()
        for job in self.jobs.values():
            if job.state in ACTIVE:
                job.state, job.detail = "paused", "上次下载未结束，点击继续"
                self.save(job)
        self.db.close()
