"""Time a full EXE upgrade and a reopen on a synthetic 50,000-row 1.0 db."""

from performance import ROOT, db, clean, run
import sqlite3
import json


def records():
    for i in range(50000):
        row = dict(
            key=str(i),
            aid=str(i + 1),
            folder=str(db / "合成目录" / str(i)),
            formats=["images"],
            created="2026",
            state="done",
            title=f"测试 {i}",
            detail="",
            count=10,
            total=10,
            percent=100,
            attempts=1,
        )
        yield str(i), json.dumps(row)


if __name__ == "__main__":
    clean()
    path = db / "history.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE tasks(id TEXT PRIMARY KEY,data TEXT NOT NULL)")
    conn.executemany("INSERT INTO tasks VALUES(?,?)", records())
    conn.commit()
    conn.close()
    with (ROOT / "build/migration.jsonl").open("w") as report:
        for _ in range(2):
            sample = run()
            sample["scenario"] = "migration" if _ == 0 else "reopen"
            sample["cold"] = _ == 0
            print(sample, flush=True)
            print(json.dumps(sample), file=report, flush=True)
    (backup,) = (db / "backups").glob("history-*.sqlite3")
    for f in (backup, path):
        con = sqlite3.connect(f)
        try:
            assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            rows = con.execute("SELECT id,data FROM tasks ORDER BY rowid")
            assert all(a == b for a, b in zip(rows, records(), strict=True))
        finally:
            con.close()
    print("Backup and active table both match all 50000 records")
