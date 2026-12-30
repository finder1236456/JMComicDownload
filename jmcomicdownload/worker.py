"""Private NDJSON worker. The request loop is the sole SQLite writer."""

import os
import sys

from . import __version__


def main():
    # Reserve the protocol handle before importing third-party code.
    output = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)
    import json
    from pathlib import Path
    from queue import Empty, Queue
    from threading import BoundedSemaphore, Lock, Thread

    pending = Queue(maxsize=64)
    output_lock = Lock()
    queries = BoundedSemaphore(4)
    covers = BoundedSemaphore(4)

    def read():
        try:
            while line := sys.stdin.buffer.readline(1048577):
                if len(line) > 1048576 or not line.endswith(b"\n"):
                    break
                msg = json.loads(line)
                pending.put(msg)
                if msg.get("method") == "shutdown":
                    break
        finally:
            pending.put(None)

    def send(**data):
        payload = json.dumps(
            dict(v=1, **data), ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        if len(payload) > 1048574:
            payload = json.dumps(
                {"v": 1, "id": data.get("id"), "error": "Response too large"}
            ).encode()
        with output_lock:
            output.write(payload + b"\n")

    def discover(req, slots, timeout):
        # Do not block SQLite, progress events or queue controls on network I/O.
        try:
            from .discovery import query

            result = query(req["method"], req["params"], timeout)
            send(id=req["id"], data=result)
        except Exception:  # noqa: BLE001 - Never forward raw remote response bodies to the UI.
            send(id=req["id"], error="获取发现内容失败，请检查网络后重试")
        finally:
            slots.release()

    Thread(target=read, daemon=True).start()
    svc = None
    revision = 0
    try:
        while True:
            if svc:
                svc.tick()
                if revision != svc.revision:
                    revision = svc.revision
                    send(event="changed", revision=revision)
            try:
                req = pending.get(timeout=0.12 if svc and svc.running else None)
            except Empty:
                continue
            if req is None:
                break
            try:
                if req["v"] != 1:
                    raise ValueError("后台协议不兼容")
                method = req["method"]
                if method == "media.init" and svc:
                    path = Path(req["params"]["path"])
                    version = Path(sys.argv[1]) / "runtime" / "win-x64" / __version__
                    if (
                        path.name != "Lib"
                        or path.parent.parent != version
                        or ".media-" not in path.parent.name
                        or not path.is_dir()
                    ):
                        raise ValueError("Invalid media runtime")
                    if str(path) not in sys.path:
                        sys.path.append(str(path))
                    send(id=req["id"], data=True)
                    continue
                if method == "shutdown":
                    if svc:
                        svc.close()
                    svc = None
                    send(id=req["id"], data=True)
                    break
                if method == "selftest" and svc is not None:
                    from jmcomicdownload.verify import bundled_tests

                    send(id=req["id"], data=bundled_tests())
                    continue
                if not svc:
                    if method != "hello":
                        raise ValueError("请先握手")
                    from jmcomicdownload.service import Service

                    svc = Service(Path(sys.argv[1]), req["params"]["downloads"])
                if method.startswith("discover."):
                    slots = covers if method == "discover.cover" else queries
                    if not slots.acquire(blocking=False):
                        send(id=req["id"], error="请求较多，请稍后重试")
                        continue
                    Thread(
                        target=discover,
                        args=(req, slots, svc.config["timeout"]),
                        daemon=True,
                    ).start()
                    continue
                send(id=req["id"], data=svc.request(method, req["params"]))
            except Exception as exc:  # noqa: BLE001 - Report request failures without stopping the worker.
                send(id=req["id"], error=f"{type(exc).__name__} {exc}"[:1200])
    finally:
        if svc:
            svc.close()


if __name__ == "__main__":
    main()
