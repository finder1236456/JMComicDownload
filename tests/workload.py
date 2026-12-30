"""Sample an offline batch using the real scheduler, Pillow and ZIP/PDF/PNG writers."""

from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import threading
import time

from performance import ROOT, psutil

sys.path.insert(0, str(ROOT))
from jmcomicdownload.test_center import OfflineTests
from jmcomicdownload.service import Service
from jmcomicdownload.engine import run_job


def exercise():
    from copy import copy
    from PIL import Image
    from io import BytesIO

    sample = OfflineTests()
    sample.setUp()
    proc = psutil.Process()

    def rss():
        memory = proc.memory_info()
        return [round(v / 1048576, 1) for v in (memory.private, memory.rss)]

    def image(url):
        response = sample.image_response(url)
        with Image.new("RGB", (1200, 1800), "teal") as page, BytesIO() as buf:
            page.save(buf, format="PNG")
            response.resp.content = buf.getvalue()
        return response

    sample.client.get_jm_image = image

    def runner(job, stop, report, **kwargs):
        kwargs["factory"] = lambda: (sample.option, copy(sample.client))
        run_job(job, stop, report, **kwargs)

    try:
        with TemporaryDirectory() as temp:
            svc = Service(Path(temp), temp, runner)
            try:
                values = [rss()]
                done = threading.Event()

                def observe():
                    while not done.wait(0.025):
                        values.append(rss())

                sampler = threading.Thread(target=observe, daemon=True)
                sampler.start()
                try:
                    svc.request(
                        "tasks.add",
                        dict(
                            requestId="offline",
                            path=temp,
                            text="1 2 3 4 5 6",
                            formats=["images", "zip", "pdf", "png"],
                        ),
                    )
                    until = time.monotonic() + 60
                    while True:
                        svc.tick()
                        if not svc.running:
                            break
                        if time.monotonic() > until:
                            raise TimeoutError()
                        time.sleep(0.02)
                    assert svc.listing({})["counts"].get("done") == 6, svc.listing({})
                finally:
                    done.set()
                    sampler.join()
                print(
                    "private/rss MiB, initial",
                    values[0],
                    "peak",
                    [max(column) for column in zip(*values)],
                    "done",
                    rss(),
                )
            finally:
                svc.close()
    finally:
        sample.doCleanups()


if __name__ == "__main__":
    exercise()
