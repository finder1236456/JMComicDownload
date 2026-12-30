"""Fetch pinned redistributables on the build machine only."""

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
import shutil

TOOLS = Path(__file__).resolve().parents[2] / "build" / "v2tools"
ARTIFACTS = {
    "python-3.12.6-embed-amd64.zip": (
        "https://www.python.org/ftp/python/3.12.6/python-3.12.6-embed-amd64.zip",
        "a86a2e28870967745d255cc597d1e4d19ae79e65e927cdc324baa0256202231c",
    ),
    "MicrosoftEdgeWebview2Setup.exe": (
        "https://msedge.sf.dl.delivery.mp.microsoft.com/filestreamingservice/files/63f5c9e2-3ccf-47c3-88cc-36a62477a1c5/MicrosoftEdgeWebview2Setup.exe",
        "63e5bf691a7ef836950a28ab98dca63a0572bdadabe15a69588e61cf7f1812a1",
    ),
}


def verify(path, expected):
    with path.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != expected:
            raise ValueError(
                f"Unexpected digest for {path}. Check the redistributable version."
            )


def provision():
    TOOLS.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in ARTIFACTS.items():
        dest = TOOLS / name
        if not dest.exists():
            temp = NamedTemporaryFile(dir=TOOLS, delete=False)
            path = Path(temp.name)
            try:
                with temp, urlopen(url, timeout=120) as stream:
                    shutil.copyfileobj(stream, temp)
                verify(path, digest)
                path.rename(dest)
            finally:
                path.unlink(missing_ok=True)
        verify(dest, digest)
        print(name, "OK")


if __name__ == "__main__":
    provision()
