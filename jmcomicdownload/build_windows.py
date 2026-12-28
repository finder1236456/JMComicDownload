"""Build from the repository root with python -m jmcomicdownload.build_windows."""
from pathlib import Path
import subprocess
import sys

from PIL import Image
from PySide6.QtGui import QImage

from . import APP_NAME, __version__
from .ui import ICONS

ROOT = Path(__file__).resolve().parent.parent


def make_icon(work):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 32 32">'
           '<rect width="32" height="32" rx="8" fill="#087a69"/>'
           f'<path transform="translate(4 4)" d="{ICONS["download"]}" fill="none" '
           'stroke="white" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    png = work / "app.png"
    ico = work / "app.ico"
    if not QImage.fromData(svg.encode(), "SVG").save(str(png)):
        raise RuntimeError("Cannot render app icon")
    with Image.open(png) as source:
        source.save(ico, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    return ico


def build():
    if sys.platform != "win32":
        raise SystemExit("Build the Windows executable on Windows.")
    import curl_cffi
    from PyInstaller.utils.win32.versioninfo import load_version_info_from_text_file
    work = ROOT / "build" / "jmcenter"
    work.mkdir(parents=True, exist_ok=True)
    icon = make_icon(work)
    package = Path(__file__).resolve().parent
    version = work / "version.txt"
    number = tuple(int(x) for x in __version__.split(".")) + (0,)
    version.write_text(f"""VSVersionInfo(
    ffi=FixedFileInfo(filevers={number}, prodvers={number}),
    kids=[StringFileInfo([StringTable('040904B0', [
        StringStruct('FileDescription', '{APP_NAME}'),
        StringStruct('ProductName', '{APP_NAME}'),
        StringStruct('ProductVersion', '{__version__}'),
        StringStruct('FileVersion', '{__version__}'),
        StringStruct('OriginalFilename', '{APP_NAME}.exe')
    ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])""", encoding="utf-8")
    load_version_info_from_text_file(str(version))
    args = [
        sys.executable, "-m", "PyInstaller", "--onefile", "--windowed",
        "--clean", "--noconfirm", "--noupx", "--name", APP_NAME,
        "--workpath", str(work), "--specpath", str(work),
        "--distpath", str(ROOT / "dist"), "--paths", str(ROOT),
        "--version-file", str(version), "--icon", str(icon),
        "--exclude-module", "jmcomic.cli", "--exclude-module", "jmcomic.__main__",
        "--add-data", f"{ROOT / 'licenses'}:licenses",
        "--add-data", f"{icon}:jmcomicdownload",
        "--add-data", f"{package / 'style.qss'}:jmcomicdownload",
        "--hidden-import", "PySide6.QtSvg", "--collect-data", "certifi",
        "--copy-metadata", "curl_cffi", "--exclude-module", "tkinter",
    ]
    for dependency in ("jmcomic", "Pillow", "reportlab", "PySide6-Essentials",
                       "shiboken6", "PyYAML", "pycryptodome", "certifi", "cffi", "charset-normalizer"):
        args.extend(["--copy-metadata", dependency])
    libs = Path(curl_cffi.__file__).resolve().parent.parent / "curl_cffi.libs"
    for dll in libs.glob("*.dll"):
        args.extend(["--add-binary", f"{dll}:curl_cffi.libs"])
    subprocess.run([*args, str(package / "windows.py")], cwd=ROOT, check=True)


if __name__ == "__main__":
    build()
