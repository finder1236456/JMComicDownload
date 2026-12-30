"""Single SQLite writer. Worker threads send immutable updates through events."""

from collections import deque
from dataclasses import dataclass, replace
from functools import partial
import json
from pathlib import Path
from queue import SimpleQueue, Empty
import re
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from . import __version__
from .engine import ACTIVE, FORMATS, Paused, parse_ids, run_job, jm_client
from .repository import Store

DEFAULTS = dict(
    formats=["images"],
    tasks=2,
    images=3,
    retries=2,
    timeout=25,
    tray=False,
    theme="auto",
)


def signature(path):
    import hashlib

    st = path.stat()
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return f"{st.st_dev}-{st.st_ino}-{st.st_size}-{digest}"


def plain(path):
    return all(not (p.is_symlink() or p.is_junction()) for p in (path, *path.parents))


def legacy_paths(job):
    """Match only paths that the 1.x writer could produce for this job."""
    base = Path(job.folder)
    if not re.fullmatch(rf"JM{job.aid}(?: \([1-9][0-9]*\))?", base.name):
        raise ValueError("目录名与作品编号不符")
    for fmt in ("zip", "pdf", "png"):
        if fmt in job.formats:
            yield base / f"JM{job.aid}.{fmt}"

    original = "images" in job.formats
    if not original and job.state == "done":
        return  # Successful exports already removed their temporary pages.
    source = base / ("原始图片" if original else ".pages")
    if not plain(source) or not source.is_dir():
        return
    for chapter in sorted(source.iterdir()):
        match = re.fullmatch(r"([0-9]{4,})-[0-9]+", chapter.name)
        if not match or not int(match[1]) or f"{int(match[1]):04d}" != match[1]:
            continue
        if not plain(chapter) or not chapter.is_dir():
            continue
        for page in sorted(chapter.iterdir()):
            if re.fullmatch(r"[0-9]{5,}\.(?:jpe?g|webp|png|gif|avif|bmp)", page.name):
                number = int(page.stem)
                if (
                    number
                    and page.stem == f"{number:05d}"
                    and (not job.total or number <= job.total)
                ):
                    yield page


@dataclass
class DeletePlan:
    attempts: int
    state: str
    folder: str
    paths: dict[Path, str] | None = None
    legacy: bool = False
    warning: str = ""


def recycle(path):
    """Require the shell's undo facility. No recursive removal or unlink fallback."""
    import ctypes as c
    from ctypes import wintypes as w

    class FileOp(c.Structure):
        _pack_ = 1 if c.sizeof(c.c_void_p) == 4 else 8
        _fields_ = [
            ("hwnd", w.HWND),
            ("op", w.UINT),
            ("src", w.LPCWSTR),
            ("dest", w.LPCWSTR),
            ("flags", w.WORD),
            ("aborted", w.BOOL),
            ("maps", w.LPVOID),
            ("title", w.LPCWSTR),
        ]

    if not path.is_file() or not plain(path) or path.stat().st_nlink != 1:
        raise ValueError("文件类型或位置已变更")
    if c.windll.kernel32.GetDriveTypeW(str(path.anchor)) != 3:
        raise ValueError("仅支持本地固定磁盘上的文件")

    # SHQueryRecycleBin counts the entire bin; it cannot predict this file's fate.
    # Ask the shell to warn if it would have to permanently delete the file.
    if not path.is_absolute() or any(ch in str(path) for ch in "*?"):
        raise ValueError("无法安全回收此路径")
    allow_undo, want_nuke_warning = 0x40, 0x4000
    no_recursion, no_connected_elements = 0x1000, 0x2000
    flags = allow_undo | want_nuke_warning | no_recursion | no_connected_elements
    flags |= 0x400 | 0x4 | 0x10  # No error UI, silent progress, no duplicate confirmation.
    op = FileOp(None, 3, str(path) + "\0", None, flags, False, None, None)
    if c.windll.shell32.SHFileOperationW(c.byref(op)) or op.aborted or path.exists():
        raise OSError("无法移入回收站")


def thumbnail(source, dest):
    from PIL import Image

    try:
        with Image.open(source) as im:
            im.thumbnail((144, 192))
            from .exports import atomic_file

            if not plain(dest):
                return
            with atomic_file(dest) as temp:
                im.convert("RGB").save(temp, format="JPEG", quality=85)
    except (OSError, ValueError, Image.DecompressionBombError):
        return


class Service:
    def __init__(self, root, downloads, runner=run_job, trash=recycle):
        self.store = Store(root)
        self.db = self.store.db
        self.root = root
        self.covers = root / "covers"
        self.covers.mkdir(exist_ok=True)
        if not plain(self.covers):
            raise ValueError("封面目录不安全")
        self.defaults = dict(DEFAULTS, path=downloads, last=None)
        row = self.db.execute("SELECT data FROM settings_v2").fetchone()
        self.config = {**self.defaults, **(json.loads(row[0]) if row else {})}
        self.running = {}
        self.rates = {}
        self.events = SimpleQueue()
        self.gate = Lock()
        self.slots = BoundedSemaphore(self.config["images"])
        self.runner = runner
        self.trash = trash
        self.preview = None
        self.closing = False
        self.deleting = set()
        self.revision = 1

    def prefs(self, p):
        conf = {k: p[k] for k in self.defaults if k != "last"}
        for key, lo, hi in [
            ("tasks", 1, 4),
            ("images", 1, 8),
            ("retries", 0, 8),
            ("timeout", 5, 120),
        ]:
            if type(conf[key]) != int or not lo <= conf[key] <= hi:
                raise ValueError(f"{key} 有效范围 {lo}–{hi}")
        if (
            not Path(conf["path"]).is_absolute()
            or not conf["formats"]
            or not set(conf["formats"]) <= set(FORMATS)
            or type(conf["tray"]) != bool
            or conf["theme"] not in ["auto", "sun", "moon"]
        ):
            raise ValueError("无效的设置")
        conf["last"] = (
            self.config["last"]
            if all(self.config[k] == conf[k] for k in ["path", "formats"])
            else None
        )
        self.config = conf
        if not self.running:
            self.slots = BoundedSemaphore(conf["images"])
        self.save_config()
        return self.config

    def save_config(self):
        self.db.execute("DELETE FROM settings_v2")
        self.db.execute("INSERT INTO settings_v2 VALUES(?)", (json.dumps(self.config),))

    def launch(self, job):
        key = job.key
        stop = Event()
        settings = self.config.copy()

        def report(**fields):
            self.events.put((key, fields))

        def produced(path):
            report(file=(str(path.relative_to(job.folder)), signature(path)))

        def execute():
            try:
                self.runner(
                    replace(job),
                    stop,
                    report,
                    factory=partial(
                        jm_client, settings["retries"], settings["timeout"]
                    ),
                    workers=settings["images"],
                    slots=self.slots,
                    export_gate=self.gate,
                    received=lambda size: report(sample=(monotonic(), size)),
                    produced=produced,
                    cover=lambda page: thumbnail(page, self.covers / (key + ".jpg")),
                )
            except Paused:
                report(state="paused", detail="已保留下载进度")
            except Exception as exc:
                if stop.is_set():
                    report(state="paused", detail="已保留下载进度")
                else:
                    text = re.sub(r"https?://\S+", "[远程地址]", str(exc))
                    report(
                        state="failed", detail=(type(exc).__name__ + " " + text)[:1000]
                    )
            else:
                report(state="done", percent=100, detail="")

        job.state = "running"
        job.detail = "读取作品信息"
        job.attempts += 1
        self.store.save(job)
        thread = Thread(target=execute, daemon=True)
        self.running[key] = (stop, thread)
        self.rates[key] = (monotonic(), deque())
        thread.start()

    def tick(self):
        updates = {}
        with self.db:
            for _ in range(5000):
                try:
                    key, change = self.events.get_nowait()
                except Empty:
                    break
                if key not in self.running:
                    continue
                if "sample" in change:
                    self.rates[key][1].append(change["sample"])
                elif "file" in change:
                    self.db.execute(
                        "INSERT OR REPLACE INTO files_v2 VALUES(?,?,?)",
                        (key, *change["file"]),
                    )
                else:
                    updates.setdefault(key, {}).update(change)
            for key, fields in updates.items():
                job = self.store.get(key)
                if job.state == "pausing" and "state" not in fields:
                    fields.pop("detail", None)
                if "state" in fields:
                    self.running.pop(key)
                    self.rates.pop(key, None)
                vars(job).update(fields)
                self.store.save(job)
                self.revision += 1
            if not self.running:
                self.slots = BoundedSemaphore(self.config["images"])
            free = self.config["tasks"] - len(self.running)
            if free > 0 and not self.closing:
                for (key,) in self.db.execute(
                    "SELECT id FROM idx_v2 WHERE state='queued' ORDER BY seq LIMIT ?",
                    (free,),
                ).fetchall():
                    if key not in self.deleting:
                        self.launch(self.store.get(key))
                        self.revision += 1

    def speed(self, key):
        if key not in self.rates:
            return None
        start, q = self.rates[key]
        now = monotonic()
        while q and now - q[0][0] > 5:
            q.popleft()
        if not q or now - start < 0.5:
            return None
        return round(sum(size for _, size in q) / min(5, now - start))

    def listing(self, p):
        result = self.store.listing(p)
        for row in result["items"]:
            row["speedBps"] = self.speed(row["key"])
            if not row["total"]:
                row.update(total=None, count=None, percent=None)
        rates = [self.speed(k) for k in self.running]
        result.update(
            speedBps=sum(rates) if rates and None not in rates else None,
            revision=self.revision,
        )
        return result

    def action(self, p):
        ok = []
        op = p["op"]
        if op not in ["pause", "resume", "retry"]:
            raise ValueError("无效操作")
        if "view" in p:
            view = p["view"]
            if view not in ("all", "queued", "running", "failed", "paused"):
                raise ValueError("无效的批量分类")
            states = {
                "pause": ["running", "queued"],
                "resume": ["paused"],
                "retry": ["failed"],
            }[op]
            keys = [
                key
                for st in states
                if view in ["all", st]
                for (key,) in self.db.execute(
                    "SELECT id FROM idx_v2 WHERE state=? ORDER BY seq", (st,)
                )
            ]
        else:
            keys = self.targets(p)
        for key in keys:
            job = self.store.get(key)
            if op == "pause" and job.state == "running":
                self.running[key][0].set()
                job.state, job.detail = "pausing", "等待在途操作结束"
            elif op == "pause" and job.state == "queued":
                job.state, job.detail = "paused", ""
            elif (op, job.state) in [("resume", "paused"), ("retry", "failed")]:
                job.state, job.detail = "queued", "等待继续"
            else:
                continue
            self.store.save(job)
            ok.append(key)
        self.revision += 1
        return dict(ok=ok[:500], processed=len(ok))

    def targets(self, p):
        keys = p.get("keys")
        if (
            not isinstance(keys, list)
            or not 1 <= len(keys) <= 500
            or not all(isinstance(k, str) for k in keys)
        ):
            raise ValueError("请选择 1 至 500 项")
        return list(dict.fromkeys(keys))

    def file_plan(self, job):
        base = Path(job.folder)
        (owned,) = self.db.execute(
            "SELECT owned FROM idx_v2 WHERE id=?", (job.key,)
        ).fetchone()
        if ".." in base.parts or not plain(base):
            raise ValueError("目录包含链接或异常路径")
        if owned:
            candidates = (
                (base / name, sig)
                for name, sig in self.db.execute(
                    "SELECT path,signature FROM files_v2 WHERE id=? ORDER BY path",
                    (job.key,),
                )
            )
        else:
            candidates = ((path, None) for path in legacy_paths(job))
        paths = {}
        for path, sig in candidates:
            if not path.is_relative_to(base) or ".." in path.parts or not plain(path):
                raise ValueError("文件包含链接或异常路径")
            if not path.exists():
                continue
            if not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError(f"无法安全回收 {path.name}")
            paths[path] = sig if owned else signature(path)
        if not owned and not paths:
            raise ValueError("未找到符合旧版命名规则的文件")
        return paths, not owned

    def deletion_preview(self, p):
        items = []
        snapshot = {}
        for key in self.targets(p):
            j = self.store.get(key)
            plan = DeletePlan(j.attempts, j.state, j.folder)
            if p.get("includeFiles", True):
                try:
                    plan.paths, plan.legacy = self.file_plan(j)
                except (OSError, ValueError) as exc:
                    plan.warning = str(exc)
            snapshot[key] = plan
            items.append(
                dict(
                    key=key,
                    aid=j.aid,
                    folder=j.folder,
                    title=j.title,
                    state=j.state,
                    files=len(plan.paths) if plan.paths is not None else None,
                    legacy=plan.legacy,
                    warning=plan.warning,
                    sample=[
                        str(path.relative_to(j.folder))
                        for path in list(plan.paths or {})[:5]
                    ],
                )
            )
        token = uuid4().hex
        self.preview = (token, monotonic() + 180, snapshot)
        return dict(token=token, items=items)

    def delete_snapshot(self, p):
        if (
            not self.preview
            or p["token"] != self.preview[0]
            or monotonic() > self.preview[1]
        ):
            raise ValueError("确认已失效，请重新打开")
        return self.preview[2]

    def deletion_files(self, p):
        plan = self.delete_snapshot(p).get(p["key"])
        offset = p["offset"]
        if not plan or not plan.paths or type(offset) is not int or offset < 0:
            raise ValueError("无效的文件清单请求")
        return [
            str(path.relative_to(plan.folder))
            for path in list(plan.paths)[offset : offset + 50]
        ]

    def delete(self, p):
        snapshot = self.delete_snapshot(p)
        self.preview = None
        remove = p.get("deleteFiles", False)
        if type(remove) is not bool:
            raise ValueError("删除范围无效")
        errors = []
        ok = []
        for key, plan in snapshot.items():
            if remove and plan.paths is None:
                errors.append(
                    f"{Path(plan.folder).name} {plan.warning or '请先查看文件清单'}"
                )
            else:
                self.deleting.add(key)
        try:
            for key in self.deleting:
                if key in self.running:
                    self.running[key][0].set()
            deadline = monotonic() + 8
            while self.deleting.intersection(self.running) and monotonic() < deadline:
                for k in list(self.deleting.intersection(self.running)):
                    self.running[k][1].join(0.03)
                self.tick()
            for key, plan in snapshot.items():
                if key not in self.deleting:
                    continue
                try:
                    job = self.store.get(key)
                    if (
                        key in self.running
                        or job.attempts != plan.attempts
                        or job.folder != plan.folder
                        or (plan.state not in ACTIVE and job.state != plan.state)
                    ):
                        raise ValueError("任务状态变化，请重新确认")
                    if remove:
                        files, legacy = self.file_plan(job)
                        if files != plan.paths or legacy != plan.legacy:
                            raise ValueError("文件范围变化，请重新确认")
                        if (
                            not legacy
                        ):  # Legacy signatures were recomputed by file_plan.
                            for path, sig in files.items():
                                if signature(path) != sig:
                                    raise ValueError(f"文件已变化 {path.name}")
                        for path in files:
                            self.trash(path)
                    self.store.remove(key)
                    ok.append(key)
                except (ValueError, OSError) as error:
                    errors.append(f"{Path(plan.folder).name} {error}")
        finally:
            self.deleting.clear()
        self.revision += 1
        return dict(ok=ok, errors=errors)

    def cover(self, key, cached=False):
        import base64

        job = self.store.get(key)
        path = self.covers / (key + ".jpg")
        if not path.exists() and job.state != "queued":
            for sub in ["原始图片", ".pages"]:
                folder = Path(job.folder) / sub
                if folder.is_dir() and plain(folder):
                    first = next(
                        (f for f in sorted(folder.glob("0001-*/00001.*")) if plain(f)),
                        None,
                    )
                    if first:
                        if cached:
                            return False
                        thumbnail(first, path)
                        break
            if not path.exists() and plain(Path(job.folder)):
                import zipfile

                archive = Path(job.folder) / f"JM{job.aid}.zip"
                if "zip" in job.formats and plain(archive) and archive.is_file():
                    if cached:
                        return False
                    try:
                        with zipfile.ZipFile(archive) as book:
                            entry = next(
                                (
                                    i
                                    for i in book.infolist()
                                    if i.filename.lower().endswith(".png")
                                ),
                                None,
                            )
                            if entry and entry.file_size <= 32 * 1024 * 1024:
                                with book.open(entry) as image:
                                    thumbnail(image, path)
                    except (OSError, zipfile.BadZipFile, RuntimeError):
                        pass
        if not path.exists() or not plain(path) or path.stat().st_size > 150000:
            return None
        return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode(
            "ascii"
        )

    def request(self, method, p):
        if method == "hello":
            return {"v": 1, "version": __version__}
        if method == "tasks.list":
            return self.listing(p)
        if method == "tasks.preview":
            return parse_ids(p["text"])
        if method == "preferences.get":
            return self.config
        if method == "folder.get":
            return self.store.get(p["key"]).folder
        if method in ("cover.get", "cover.cached"):
            return self.cover(p["key"], method == "cover.cached")
        if method == "deletion.preview":
            return self.deletion_preview(p)
        if method == "deletion.files":
            return self.deletion_files(p)
        if method in ("cache.clear", "cache.info"):
            files = [
                f
                for f in self.covers.glob("*.jpg")
                if f.is_file() and plain(f) and re.fullmatch(r"[a-f0-9]{32}", f.stem)
            ]
            if method == "cache.clear":
                for f in files:
                    f.unlink(missing_ok=True)
                return 0
            return sum(f.stat().st_size for f in files)
        rid = p.get("requestId")
        if not isinstance(rid, str) or not re.fullmatch(r"[\w-]{1,80}", rid):
            raise ValueError("缺少操作编号")
        import hashlib

        body = hashlib.sha256(
            json.dumps([method, p], sort_keys=True).encode()
        ).hexdigest()
        prior = self.db.execute(
            "SELECT body,result FROM receipts_v2 WHERE id=?", (rid,)
        ).fetchone()
        if prior:
            if prior[0] != body:
                raise ValueError("操作编号冲突")
            return json.loads(prior[1])
        with self.db:
            if method == "preferences.set":
                result = self.prefs(p)
            elif method == "tasks.add":
                result = self.store.add(p["text"], p["path"], p["formats"])
                if result["added"]:
                    self.config["last"] = dict(path=p["path"], formats=p["formats"])
                    self.save_config()
            elif method == "tasks.action":
                result = self.action(p)
            elif method == "deletion.confirm":
                result = self.delete(p)
            else:
                raise ValueError("不支持的操作")
            self.db.execute(
                "INSERT INTO receipts_v2 VALUES(?,?,?)", (rid, body, json.dumps(result))
            )
            self.db.execute(
                "DELETE FROM receipts_v2 WHERE rowid <= (SELECT max(rowid)-1000 FROM receipts_v2)"
            )
            self.revision += 1
            return result

    def close(self):
        self.closing = True
        for stop, _ in self.running.values():
            stop.set()
        for _, thread in list(self.running.values()):
            thread.join(0.2)
        self.tick()
        with self.db:
            for (key,) in self.db.execute(
                "SELECT id FROM idx_v2 WHERE state IN ('running','queued','pausing')"
            ).fetchall():
                job = self.store.get(key)
                job.state, job.detail = "paused", "上次下载未结束，点击继续"
                self.store.save(job)
        self.db.close()
