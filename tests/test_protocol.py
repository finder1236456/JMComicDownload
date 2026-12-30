"""No network or system profile is needed for these worker protocol checks."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class ProtocolTests(unittest.TestCase):
    def run_worker(self, requests, tail=b""):
        with TemporaryDirectory() as tmp:
            data = (
                b"".join(
                    json.dumps({"id": i, "v": 1, **q}).encode() + b"\n"
                    for i, q in enumerate(requests)
                )
                + tail
            )
            program = """
import sys
def reject(event, args):
    if event in ('socket.connect','socket.getaddrinfo','socket.bind'):
        raise RuntimeError("Unexpected network activity")
sys.addaudithook(reject)
from jmcomicdownload.worker import main
main()
"""
            proc = subprocess.run(
                [sys.executable, "-B", "-c", program, tmp],
                cwd=Path(__file__).resolve().parents[1],
                input=data,
                capture_output=True,
                timeout=15,
                check=True,
            )
            result = [json.loads(line) for line in proc.stdout.splitlines()]
            return {r["id"]: r for r in result if "id" in r}

    def test_handshake_and_errors(self):
        methods = [
            {"method": "tasks.list", "params": {}},
            {"method": "hello", "v": 9},
            {"method": "hello", "params": {"downloads": "C:\\offline"}},
            {"method": "tasks.list", "params": {}},
            {"method": "unknown", "params": {"requestId": "unknown"}},
            {
                "method": "tasks.add",
                "params": {
                    "requestId": "bad",
                    "text": "1",
                    "formats": ["zip"],
                    "path": "relative",
                },
            },
            {"method": "media.init", "params": {"path": "C:\\unverified\\Lib"}},
            {"method": "shutdown"},
        ]
        replies = self.run_worker(methods)
        for i in (0, 1, 4, 5, 6):
            self.assertIn("error", replies[i])
        self.assertEqual(replies[2]["data"]["v"], 1)
        self.assertEqual(replies[3]["data"]["items"], [])
        self.assertTrue(replies[7]["data"])

    def test_truncated_and_oversized(self):
        for tail in (b'{"id":2', b" " * 1048577 + b"\n"):
            self.assertEqual(self.run_worker([], tail), {})
