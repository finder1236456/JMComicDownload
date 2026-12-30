"""Build the portable Windows binary. Invoke from a build venv, not an end-user machine."""

from pathlib import Path
from hashlib import sha256
import json
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
TOOLS = BUILD / "v2tools"
BOOTSTRAPPER = TOOLS / "MicrosoftEdgeWebview2Setup.exe"
PAYLOAD = BUILD / "payload.zip"
os.chdir(ROOT)


def run(*args):
    subprocess.run(list(map(str, args)), check=True)


def digest(path):
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def freeze():
    """Package a private, isolated CPython runtime without running a freezer."""
    import importlib.metadata as metadata
    import io

    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use the pinned x64 Python 3.12 build venv")
    TOOLS.mkdir(parents=True, exist_ok=True)
    embedded = TOOLS / "python-3.12.6-embed-amd64.zip"
    if (
        digest(embedded)
        != "a86a2e28870967745d255cc597d1e4d19ae79e65e927cdc324baa0256202231c"
    ):
        raise ValueError("Unexpected Python embedded distribution")
    files = {}

    def add(archive, name, data):
        if name in files or ".." in name.split("/") or name.startswith("/"):
            raise ValueError(name)
        files[name] = [len(data), sha256(data).hexdigest()]
        entry = zipfile.ZipInfo(name)
        archive.writestr(
            entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=2
        )

    app = io.BytesIO()
    with zipfile.ZipFile(app, "w") as archive:
        for mod in [
            "__init__",
            "worker",
            "discovery",
            "service",
            "repository",
            "engine",
            "exports",
            "verify",
            "test_center",
        ]:
            name = f"jmcomicdownload/{mod}.py"
            archive.writestr(zipfile.ZipInfo(name), (ROOT / name).read_bytes())
    with zipfile.ZipFile(PAYLOAD, "w") as archive:
        with zipfile.ZipFile(embedded) as python:
            for name in sorted(python.namelist()):
                if name not in ("pythonw.exe", "python.cat", "python312._pth"):
                    add(archive, name, python.read(name))
        add(archive, "python312._pth", b"python312.zip\napp.zip\n.\n")
        add(archive, "app.zip", app.getvalue())
        for name in (
            "jmcomic",
            "Pillow",
            "reportlab",
            "curl_cffi",
            "PyYAML",
            "pycryptodome",
            "certifi",
            "cffi",
            "charset-normalizer",
            "pycparser",
            "packaging",
        ):
            dist = metadata.distribution(name)
            for rel in sorted(dist.files or []):
                if (
                    ".." in rel.parts
                    or "SelfTest" in rel.parts
                    or "__pycache__" in rel.parts
                    or rel.suffix.lower()
                    in (".pyc", ".pyi", ".pdb", ".lib", ".h", ".c", ".exe")
                    or rel.name
                    in ("INSTALLER", "RECORD", "REQUESTED", "direct_url.json")
                ):
                    continue
                f = Path(dist.locate_file(rel))
                if f.is_file():
                    add(archive, "Lib/" + rel.as_posix(), f.read_bytes())
        for f in sorted((ROOT / "licenses").glob("*")):
            if f.is_file():
                add(archive, "licenses/" + f.name, f.read_bytes())
    print("worker", len(files), "files, compressed bytes", PAYLOAD.stat().st_size)
    manifest = dict(files=files, size=PAYLOAD.stat().st_size, digest=digest(PAYLOAD))
    (BUILD / "payload.json").write_text(
        json.dumps(manifest, sort_keys=True), encoding="utf-8"
    )


def bundle(dest):
    manifest = json.loads((BUILD / "payload.json").read_text(encoding="utf-8"))
    if digest(PAYLOAD) != manifest["digest"]:
        raise ValueError("Runtime archive changed")
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "src-tauri" / "target"))
    exe = target / "release" / "JMComicDownload.exe"
    dest.mkdir(parents=True, exist_ok=True)
    output = dest / exe.name
    tmp = dest / "JMComicDownload.tmp"
    with tmp.open("wb") as out:
        for source in (exe, PAYLOAD):
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, out)
        offset = exe.stat().st_size
        setup = BOOTSTRAPPER.read_bytes()
        if sha256(setup).hexdigest() != (
            "63e5bf691a7ef836950a28ab98dca63a0572bdadabe15a69588e61cf7f1812a1"
        ):
            raise ValueError("Unexpected Microsoft WebView2 bootstrapper")
        out.write(setup)
        out.write(offset.to_bytes(8, "little") + b"JMCDV200")
    tmp.replace(output)
    print(output, output.stat().st_size, digest(output))


if __name__ == "__main__":
    if "--bundle-only" not in sys.argv:
        if "--skip-worker" not in sys.argv:
            freeze()
        if "--worker-only" in sys.argv:
            sys.exit()
        run("npm.cmd", "--prefix", "frontend", "run", "build")
        run(
            "cargo",
            "build",
            "--locked",
            "--release",
            "--manifest-path",
            "src-tauri/Cargo.toml",
        )
    bundle(ROOT / "dist" if "--deliver" in sys.argv else BUILD / "candidate")
