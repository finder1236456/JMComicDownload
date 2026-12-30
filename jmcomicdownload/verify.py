"""Offline diagnostics for the frozen worker. No user data or remote requests."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestSuite, TestResult
import sys


def bundled_tests():
    heavy = [
        k
        for k in ("jmcomic", "PIL.Image", "reportlab.pdfgen.canvas")
        if k in sys.modules
    ]
    import certifi
    from curl_cffi import Curl
    from Crypto.Cipher import AES
    from .test_center import OfflineTests
    from .service import Service

    if not Path(certifi.where()).is_file() or AES.block_size != 16:
        raise RuntimeError("Missing dependency")
    from contextlib import closing

    with closing(Curl()) as curl:
        if not curl.version():
            raise RuntimeError("Missing curl")
    tests = [
        "batch",
        "pause",
        "running_pause",
        "client_retries",
        "retry_after_restart",
        "formats",
        "export_retry",
        "zip_png_conversion",
    ]
    result = TestResult()
    TestSuite(OfflineTests("test_" + name) for name in tests).run(result)
    if not result.wasSuccessful():
        raise RuntimeError(str(result.failures + result.errors)[-950:])
    with TemporaryDirectory() as temp:
        svc = Service(Path(temp), temp)
        try:
            if svc.listing({})["total"] != 0:
                raise RuntimeError("Unexpected records in test store")
        finally:
            svc.close()
    return {"passed": result.testsRun, "eagerImports": heavy}
