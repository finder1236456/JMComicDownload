"""Verify the portable candidate layout and the embedded dependency contents."""

from hashlib import sha256
import io
import json
from pathlib import Path
import struct
import tomllib
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
frontend = ROOT / "frontend"
tauri = ROOT / "src-tauri"
version = json.loads((frontend / "package.json").read_bytes())["version"]
lock = json.loads((frontend / "package-lock.json").read_bytes())
assert lock["version"] == lock["packages"][""]["version"] == version
assert json.loads((tauri / "tauri.conf.json").read_bytes())["version"] == version
assert (
    tomllib.loads((tauri / "Cargo.toml").read_text("utf-8"))["package"]["version"]
    == version
)
packages = tomllib.loads((tauri / "Cargo.lock").read_text("utf-8"))["package"]
assert [p["version"] for p in packages if p["name"] == "jmcomicdownload"] == [version]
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
        with ZipFile(io.BytesIO(archive.read("app.zip"))) as app:
            init = app.read("jmcomicdownload/__init__.py")
            assert init == (ROOT / "jmcomicdownload/__init__.py").read_bytes()
            assert f'__version__ = "{version}"'.encode() in init.splitlines()
            assert "jmcomicdownload/discovery.py" in app.namelist()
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
        version,
        base,
        "runtime bytes",
        len(data),
        "files",
        len(manifest["files"]),
        "WebView2 online bootstrapper bytes",
        size,
    )
