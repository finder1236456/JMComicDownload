from pathlib import Path
import sys

from PySide6.QtCore import QLockFile, QStandardPaths
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, __version__
from .engine import Center
from .ui import Window


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    # Preserve the existing history path and lock across the desktop app rename.
    app.setApplicationName("JMComicCenter")
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyleSheet(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))
    storage = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    storage.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(storage / "center.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None, APP_NAME, "无法锁定下载历史，请检查程序是否已打开。")
        return 1
    try:
        downloads = Path(QStandardPaths.writableLocation(QStandardPaths.DownloadLocation))
        window = Window(Center(storage / "history.sqlite3"), downloads / "JMComic")
        icon = Path(__file__).with_name("app.ico")
        if icon.is_file():
            window.setWindowIcon(QIcon(str(icon)))
        window.show()
        return app.exec()
    finally:
        lock.unlock()
