"""Compatibility adapter for the 1.x two-column task store."""

from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from .engine import FORMATS, STATES, Job, parse_ids


def validate(job):
    folder = Path(job.folder)
    if (
        not isinstance(job.key, str)
        or not re.fullmatch(r"[\w-]{1,80}", job.key)
        or not isinstance(job.aid, str)
        or not re.fullmatch("[0-9]{1,15}", job.aid)
        or job.state not in STATES
        or not job.formats
        or not set(job.formats) <= set(FORMATS)
        or not folder.is_absolute()
        or not isinstance(job.title, str)
        or not isinstance(job.detail, str)
        or not isinstance(job.created, str)
        or not all(
            type(x) is int and x >= 0
            for x in (job.count, job.total, job.percent, job.attempts)
        )
    ):
        raise ValueError("无效的历史记录")
    return folder


class Store:
    def __init__(self, root):
        self.root = root
        path = root / "history.sqlite3"
        existing = path.is_file()
        db = self.db = sqlite3.connect(path, timeout=3)
        db.execute("PRAGMA foreign_keys=ON")
        schema = dict(
            db.execute("SELECT name,sql FROM sqlite_master WHERE type='table'")
        )
        if "tasks" in schema and [
            r[1] for r in db.execute("pragma table_info(tasks)")
        ] != ["id", "data"]:
            raise ValueError("历史数据库结构未知，未修改数据库")
        if "meta_v2" not in schema:
            if existing:
                if db.execute("pragma quick_check").fetchone()[0] != "ok":
                    raise ValueError("历史数据库校验失败，请从备份恢复")
                backup = root / "backups"
                backup.mkdir(exist_ok=True)
                if backup.is_junction() or backup.is_symlink():
                    raise ValueError("备份目录不能是链接")
                dest = backup / (
                    "history-"
                    + datetime.now().strftime("%Y%m%d-%H%M%S-")
                    + uuid4().hex
                    + ".sqlite3"
                )
                copy = sqlite3.connect(dest)
                try:
                    db.backup(copy)
                    if copy.execute("pragma integrity_check").fetchone()[0] != "ok":
                        raise ValueError("备份校验失败")
                    if (
                        "tasks" in schema
                        and copy.execute("select count(*) from tasks").fetchone()
                        != db.execute("select count(*) from tasks").fetchone()
                    ):
                        raise ValueError("备份记录数不匹配")
                finally:
                    copy.close()
            self.migrate()
        if db.execute("SELECT version FROM meta_v2").fetchone() != (1,):
            raise ValueError("请使用兼容的更新版本打开历史库")
        with db:
            for (key,) in db.execute("SELECT id FROM dirty_v2").fetchall():
                row = db.execute("SELECT data FROM tasks WHERE id=?", (key,)).fetchone()
                if row:
                    self.import_one(key, row[0])
                else:
                    db.execute("delete from idx_v2 where id=?", (key,))
                    db.execute("delete from issues_v2 where id=?", (key,))
            db.execute("DELETE FROM dirty_v2")
            for (key,) in db.execute(
                "SELECT id FROM idx_v2 WHERE state IN ('queued','running','pausing')"
            ).fetchall():
                job = self.get(key)
                db.execute(
                    "INSERT INTO interrupted_v2 VALUES(?,?,CURRENT_TIMESTAMP)",
                    (key, job.state),
                )
                job.state, job.detail = "paused", "上次下载未结束，点击继续"
                self.save(job)
        self.issues = db.execute("SELECT count(*) FROM issues_v2").fetchone()[0]

    def migrate(self):
        db = self.db
        with db:
            db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,data TEXT NOT NULL);
            CREATE TABLE meta_v2(version INTEGER);
            CREATE TABLE idx_v2(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE,aid TEXT,
                parent TEXT,state TEXT,created TEXT,title TEXT,rev INTEGER,owned INTEGER DEFAULT 0);
            CREATE TABLE issues_v2(id TEXT PRIMARY KEY,reason TEXT);
            CREATE TABLE dirty_v2(id TEXT PRIMARY KEY);
            CREATE TABLE interrupted_v2(id TEXT, prior_state TEXT, recorded TEXT);
            CREATE TABLE files_v2(id TEXT,path TEXT,signature TEXT,PRIMARY KEY(id,path),
                FOREIGN KEY(id) REFERENCES idx_v2(id) ON DELETE CASCADE);
            CREATE TABLE receipts_v2(id TEXT PRIMARY KEY,body TEXT,result TEXT);
            CREATE TABLE settings_v2(data TEXT);
            CREATE TRIGGER added_v2 AFTER INSERT ON tasks BEGIN INSERT OR REPLACE INTO dirty_v2 VALUES(NEW.id);END;
            CREATE TRIGGER changed_v2 AFTER UPDATE ON tasks BEGIN INSERT OR REPLACE INTO dirty_v2 VALUES(NEW.id);END;
            CREATE TRIGGER removed_v2 AFTER DELETE ON tasks BEGIN INSERT OR REPLACE INTO dirty_v2 VALUES(OLD.id);END;
            """)
            for key, raw in db.execute("SELECT id,data FROM tasks ORDER BY rowid"):
                self.import_one(key, raw, initial=True)
            # Build each secondary index once, inside the same transaction.
            db.execute("CREATE INDEX state_v2 ON idx_v2(state,seq)")
            db.execute("CREATE INDEX by_album_v2 ON idx_v2(aid,parent)")
            db.execute("CREATE INDEX by_date_v2 ON idx_v2(created,seq)")
            db.execute("CREATE INDEX by_title_v2 ON idx_v2(title,seq)")
            if not db.execute(
                "SELECT (SELECT count(*) FROM tasks)=(SELECT count(*) FROM idx_v2)+(SELECT count(*) FROM issues_v2)"
            ).fetchone()[0]:
                raise ValueError("迁移记录数不一致")
            db.execute("INSERT INTO meta_v2 VALUES(1)")

    def import_one(self, key, raw, *, initial=False):
        db = self.db
        try:
            job = Job(**json.loads(raw))
            folder = validate(job)
            if job.key != key:
                raise ValueError("任务键不一致")
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            db.execute("DELETE FROM idx_v2 WHERE id=?", (key,))
            db.execute(
                "INSERT OR REPLACE INTO issues_v2 VALUES(?,?)",
                (key, type(error).__name__),
            )
            return
        if not initial:
            db.execute("DELETE FROM issues_v2 WHERE id=?", (key,))
            db.execute("UPDATE idx_v2 SET owned=0 WHERE id=?", (key,))
        self.index(job, folder)

    def index(self, j, folder=None):
        self.db.execute(
            """INSERT INTO idx_v2(id,aid,parent,state,created,title,rev) VALUES(?,?,?,?,?,?,1)
            ON CONFLICT(id) DO UPDATE SET aid=excluded.aid,parent=excluded.parent,state=excluded.state,
            created=excluded.created,title=excluded.title,rev=idx_v2.rev+1""",
            (
                j.key,
                j.aid,
                str((folder or Path(j.folder)).parent).casefold(),
                j.state,
                j.created,
                j.title.casefold(),
            ),
        )

    def get(self, key):
        row = self.db.execute(
            "SELECT data FROM tasks JOIN idx_v2 USING(id) WHERE id=?", (key,)
        ).fetchone()
        if not row:
            raise ValueError("记录已变更，请刷新")
        return Job(**json.loads(row[0]))

    def save(self, j):
        self.db.execute(
            """INSERT INTO tasks VALUES (?,?) ON CONFLICT(id)
            DO UPDATE SET data=excluded.data""",
            (j.key, json.dumps(asdict(j), ensure_ascii=False)),
        )
        self.index(j)
        self.db.execute("DELETE FROM dirty_v2 WHERE id=?", (j.key,))

    def remove(self, key):
        with self.db:
            self.db.execute("DELETE FROM idx_v2 WHERE id=?", (key,))
            self.db.execute("DELETE FROM tasks WHERE id=?", (key,))
            self.db.execute("DELETE FROM dirty_v2 WHERE id=?", (key,))

    def add(self, text, base, formats):
        ids = parse_ids(text)
        if len(ids) > 500 or not formats or not set(formats) <= set(FORMATS):
            raise ValueError("每批最多 500 部，请至少选择一种有效格式")
        base = Path(base)
        if not base.is_absolute():
            raise ValueError("请选择完整的目录")
        base = base.resolve()
        base.mkdir(exist_ok=True, parents=True)
        result = {"added": [], "skipped": [], "errors": []}
        for aid in ids:
            if self.db.execute(
                "SELECT 1 FROM idx_v2 WHERE aid=? AND parent=? AND state!='done'",
                (aid, str(base).casefold()),
            ).fetchone():
                result["skipped"].append(aid)
                continue
            try:
                for i in range(1, 100001):
                    folder = base / (f"JM{aid}" if i == 1 else f"JM{aid} ({i})")
                    try:
                        folder.mkdir()
                    except FileExistsError:
                        continue
                    break
                else:
                    raise ValueError("同名文件过多")
                job = Job(
                    uuid4().hex,
                    aid,
                    str(folder),
                    list(dict.fromkeys(formats)),
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                )
                self.save(job)
                self.db.execute("UPDATE idx_v2 SET owned=1 WHERE id=?", (job.key,))
                result["added"].append(job.key)
            except OSError as error:
                result["errors"].append(f"JM{aid} {error}")
        return result

    def listing(self, params):
        view = params.get("view", "all")
        q = params.get("q", "").strip().casefold()[:200]
        limit = max(1, min(int(params.get("limit", 50)), 100))
        page = max(0, int(params.get("page", 0)))
        counts = dict(
            self.db.execute("SELECT state,count(*) FROM idx_v2 GROUP BY state")
        )
        counts["running"] = counts.get("running", 0) + counts.pop("pausing", 0)
        counts["all"] = sum(counts.values())
        filters, args = [], []
        if view == "running":
            filters.append("state IN ('running','pausing')")
        elif view not in ("all", "history"):
            if view not in STATES:
                raise ValueError("无效分类")
            filters.append("state=?")
            args.append(view)
        if q:
            filters.append("(instr(title,?)>0 OR instr('jm'||aid,?)>0)")
            args.extend([q, q])
        where = " WHERE " + " AND ".join(filters) if filters else ""
        total = (
            self.db.execute("SELECT count(*) FROM idx_v2" + where, args).fetchone()[0]
            if q
            else counts.get(view, 0)
            if view != "history"
            else counts["all"]
        )
        page = min(page, max(0, (total - 1) // limit))
        sort = params.get("sort", "smart")
        order = {
            "old": "created,seq",
            "new": "created DESC,seq DESC",
            "title": "title,seq",
        }.get(sort)
        if not order:
            order = (
                "created DESC,seq DESC"
                if view == "history"
                else """CASE state WHEN 'running' THEN 0 WHEN 'pausing' THEN 0
                WHEN 'queued' THEN 1 WHEN 'paused' THEN 2 WHEN 'failed' THEN 3 ELSE 4 END,
                CASE WHEN state IN ('queued','running','pausing') THEN seq ELSE -seq END"""
            )
        sql = f"""SELECT data,rev FROM (SELECT id,rev FROM idx_v2 {where}
                   ORDER BY {order} LIMIT ? OFFSET ?) AS selected JOIN tasks USING(id)"""
        rows = [
            dict(vars(Job(**json.loads(raw))), rev=rev)
            for raw, rev in self.db.execute(sql, (*args, limit, page * limit))
        ]
        return dict(
            items=rows, counts=counts, total=total, page=page, issues=self.issues
        )
