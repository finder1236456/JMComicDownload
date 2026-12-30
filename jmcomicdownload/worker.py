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
    from threading import Thread

    pending = Queue(maxsize=64)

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
                dict(v=1, id=data.get("id"), error="Response too large")
            ).encode()
        output.write(payload + b"\n")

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
                send(id=req["id"], data=svc.request(method, req["params"]))
            except Exception as exc:
                send(id=req["id"], error=f"{type(exc).__name__} {exc}"[:1200])
    finally:
        if svc:
            svc.close()


if __name__ == "__main__":
    main()
