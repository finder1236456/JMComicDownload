"""Compatibility entry point for the Windows release builder."""

from pathlib import Path
import runpy


def build():
    root = Path(__file__).resolve().parents[1]
    runpy.run_path(str(root / "packaging/windows/build.py"), run_name="__main__")


if __name__ == "__main__":
    build()
