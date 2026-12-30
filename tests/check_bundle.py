"""Verify the portable candidate layout and the embedded dependency contents."""

from hashlib import sha256
import io
import json
from pathlib import Path
import struct
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
package = BUILD / "candidate/JMComicDownload.exe"
manifest = json.loads((BUILD / "payload.json").read_text())
with package.open("rb") as stream:
    stream.seek(-16, 2)
    base, magic = struct.unpack("<Q8s", stream.read(16))
    assert magic == b"JMCDV200"
    stream.seek(0x3C)
    header = struct.unpack("<I", stream.read(4))[0]
    stream.seek(header)
    assert stream.read(6) == b"PE\0\0\x64\x86"
    stream.seek(header + 24 + 68)
    assert struct.unpack("<H", stream.read(2))[0] == 2  # Windows GUI
    stream.seek(base)
    data = stream.read(manifest["size"])
    assert sha256(data).hexdigest() == manifest["digest"]
    with ZipFile(io.BytesIO(data)) as archive:
        assert len(archive.infolist()) == len(manifest["files"])
        for name, (size, digest) in manifest["files"].items():
            value = archive.read(name)
            assert len(value) == size and sha256(value).hexdigest() == digest
            assert not any(
                x in name.lower()
                for x in ["pyside", "node.exe", "pyinstaller", "rustc.exe"]
            )
    size = package.stat().st_size - stream.tell() - 16
    assert size == 1_997_576, "Expected only the pinned online bootstrapper"
    installer = sha256(stream.read(size))
    assert (
        installer.hexdigest()
        == "63e5bf691a7ef836950a28ab98dca63a0572bdadabe15a69588e61cf7f1812a1"
    )
    print(
        "Windows x64 GUI",
        base,
        "runtime bytes",
        len(data),
        "files",
        len(manifest["files"]),
        "WebView2 online bootstrapper bytes",
        size,
    )
