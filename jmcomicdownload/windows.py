"""Windowed application entry point for the frozen Windows build."""
import sys

from jmcomicdownload.app import main


def run_tests(log):
    """Exercise the bundled libraries and offline pipeline without opening user history."""
    from contextlib import closing
    from pathlib import Path
    import unittest

    import certifi
    from curl_cffi import Curl
    from Crypto.Cipher import AES
    from jmcomicdownload.test_center import OfflineTests

    with closing(Curl()) as curl:
        assert curl.version()
    assert Path(certifi.where()).is_file()
    assert AES.block_size == 16
    suite = unittest.TestSuite(
        OfflineTests(name) for name in unittest.defaultTestLoader.getTestCaseNames(OfflineTests)
        if name != "test_entrypoint"  # the source test invokes python -c
    )
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def self_test():
    """A diagnostic run must never display an exception dialog on the desktop."""
    import tempfile
    import traceback
    from pathlib import Path

    try:
        with (Path(tempfile.gettempdir()) / "JMComicDownload-selftest.log").open(
                "w", encoding="utf-8") as log:
            try:
                return run_tests(log)
            except Exception:
                traceback.print_exc(file=log)
                return 1
    except OSError:
        return 2


if __name__ == "__main__":
    sys.exit(self_test() if sys.argv[1:] == ["--self-test"] else main())
