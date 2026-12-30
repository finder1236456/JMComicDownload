from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, QTimer, QSize
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from . import APP_NAME, __version__
from .engine import ACTIVE, FORMATS, STATES, parse_ids

ICONS = {
    "download": "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
    "folder": "M2 6q0-2 2-2h6l2 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2zM3 10h18",
    "paste": "M9 5H5v16h14V5h-4M9 3h6v4H9zM9 12h6m-6 4h4",
    "remove": "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
    "yes": "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0m5 0 3 3 5-6",
    "no": "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0",
    "inbox": "M2 14 6 5h12l4 9v6H2zm0 0h6l2 3h4l2-3h6M12 2v9m-3-3 3 3 3-3",
    "find": "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0m12 5 6 6",
    "pause": "M8 5v14m8-14v14",
    "resume": "M6 4v16l13-8z",
    "retry": "M4 10a8 8 0 1 1 1 7M4 4v6h6",
}


def icon(name, color="#526574"):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 24 24">'
           f'<path d="{ICONS[name]}" fill="none" stroke="{color}" stroke-width="1.8" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pix = QPixmap()
    pix.loadFromData(svg.encode(), "SVG")
    return QIcon(pix)


def label(text="", style=""):
    obj = QLabel()
    obj.setTextFormat(Qt.TextFormat.PlainText)
    obj.setObjectName(style)
    obj.setText(text)
    return obj


def button(text, callback, style="", glyph=None):
    obj = QPushButton(text)
    obj.setObjectName(style)
    obj.setCursor(Qt.CursorShape.PointingHandCursor)
    if glyph:
        obj.setIcon(icon(glyph, "white" if style == "primary" else "#526574"))
    obj.clicked.connect(callback)
    return obj


def line(parent, *widgets):
    row = QHBoxLayout()
    row.setSpacing(8)
    for widget in widgets:
        if widget is None:
            row.addStretch()
        else:
            row.addWidget(widget)
    parent.addLayout(row)
    return row


def open_folder(folder):
    path = Path(folder)
    if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        QMessageBox.warning(None, "无法打开文件夹", f"请检查目录是否存在或可访问。\n{path}")


class ShortLabel(QLabel):
    def __init__(self, style):
        super().__init__()
        self.setObjectName(style)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.full = ""

    def show_text(self, value):
        self.full = value
        self.setToolTip("<p>" + escape(value).replace("\n", "<br>") + "</p>")
        self.fit()

    def fit(self):
        self.setText(self.fontMetrics().elidedText(" ".join(self.full.split()), Qt.ElideRight, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class TaskRow(QFrame):
    def __init__(self, job, action):
        super().__init__()
        self.setObjectName("row")
        box = QVBoxLayout(self)
        box.setContentsMargins(4, 14, 4, 14)
        box.setSpacing(7)
        self.title = ShortLabel("bold")
        self.state = label()
        line(box, self.title, self.state).setStretch(0, 1)
        self.meta = ShortLabel("muted")
        box.addWidget(self.meta)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.percent = label("", "muted")
        line(box, self.bar, self.percent).setStretch(0, 1)
        self.detail = ShortLabel("note")
        self.control = button("", lambda: action(job, "pause" if job.state in ACTIVE else "resume"))
        folder = button("", lambda: open_folder(job.folder), "tool", "folder")
        folder.setToolTip("打开目录\n" + job.folder)
        self.remove = button("", lambda: action(job, "remove"), "tool", "remove")
        self.remove.setToolTip("移除记录，保留文件")
        line(box, self.detail, self.control, folder, self.remove).setStretch(0, 1)
        self.refresh(job)

    def refresh(self, job):
        self.title.show_text(f"JM{job.aid}" + ("   " + job.title if job.title else ""))
        self.meta.show_text("  ·  ".join([job.created, " / ".join(FORMATS[f] for f in job.formats),
                                         f"第 {job.attempts} 次运行" if job.attempts else "待下载"]))
        color = {"failed": "#ae3e31", "done": "#08715f", "running": "#1268a0",
                 "paused": "#8b5b11"}.get(job.state, "#526574")
        self.state.setText(STATES[job.state])
        self.state.setStyleSheet(f"color: {color};font-weight:600;font-size:13px;")
        self.bar.setValue(job.percent)
        self.bar.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}")
        self.percent.setText(f"{job.percent}%")
        count = f"{job.count} / {job.total} 页" if job.total else ""
        self.detail.show_text("    ".join(filter(None, [count, job.detail or job.folder])))
        self.detail.setStyleSheet("color:#ae3e31;" if job.state == "failed" else "")
        self.remove.setVisible(job.state not in ACTIVE)
        self.control.setVisible(job.state not in {"done", "pausing"})
        text, symbol = {"failed": ("重试", "retry"), "paused": ("继续", "resume")}.get(
            job.state, ("暂停", "pause"))
        self.control.setText(text)
        self.control.setIcon(icon(symbol))


class Window(QWidget):
    def __init__(self, center, default_path):
        super().__init__()
        self.center = center
        self.rows = {}
        self.order = []
        self.setWindowTitle(f"{APP_NAME}  {__version__}")
        self.setObjectName("window")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowIcon(icon("download", "#087a69"))
        self.resize(1090, 712)
        self.setMinimumSize(820, 570)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QFrame()
        header.setObjectName("header")
        outer.addWidget(header)
        head = QHBoxLayout(header)
        head.setContentsMargins(24, 14, 24, 14)
        head.setSpacing(12)
        logo = label("", "logo")
        logo.setFixedSize(40, 40)
        logo.setAlignment(Qt.AlignCenter)
        logo.setPixmap(icon("download", "white").pixmap(26))
        head.addWidget(logo)
        head.addWidget(label(APP_NAME, "brand"))
        head.addWidget(label("v" + __version__, "muted"))
        head.addStretch()
        head.addWidget(label("本地下载   /   local", "local"))
        head.addWidget(button("关于", self.about, "tool"))

        body = QHBoxLayout()
        body.setContentsMargins(20, 18, 20, 10)
        body.setSpacing(16)
        outer.addLayout(body, 1)
        form = QFrame()
        form.setObjectName("sheet")
        form.setFixedWidth(340)
        body.addWidget(form)
        left = QVBoxLayout(form)
        left.setContentsMargins(20, 18, 20, 20)
        left.setSpacing(9)
        line(left, label("新建下载", "h2"), None,
             button(" 粘贴", self.paste, "tool", "paste"))
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("输入作品编号或 /album/ 链接\n可用换行、空格或逗号分隔")
        self.input.setMinimumHeight(74)
        self.input.setTabChangesFocus(True)
        left.addWidget(self.input, 1)
        self.counter = label("支持批量添加，自动去重", "muted")
        line(left, self.counter, None, button("清空", self.input.clear, "tool"))
        self.input.textChanged.connect(self.count_input)
        left.addSpacing(4)
        line(left, label("导出格式", "bold"), None, label("可多选", "muted"))
        formats = QGridLayout()
        formats.setSpacing(8)
        self.choices = {}
        for i, (key, text) in enumerate(FORMATS.items()):
            choice = QPushButton(" ZIP (PNG)" if key == "zip" else " " + text)
            if key == "zip":
                choice.setToolTip("压缩包内按章节存放 PNG 图片，保留原分辨率")
            choice.setObjectName("format")
            choice.setCheckable(True)
            choice.setCursor(Qt.PointingHandCursor)
            choice.setIconSize(QSize(18, 18))
            choice.setIcon(icon("no", "#8698a5"))
            choice.toggled.connect(lambda on, b=choice: b.setIcon(
                icon("yes", "#087a69") if on else icon("no", "#8698a5")))
            choice.setChecked(i == 0)
            formats.addWidget(choice, i // 2, i % 2)
            self.choices[key] = choice
        left.addLayout(formats)
        left.addSpacing(8)
        left.addWidget(label("保存位置", "bold"))
        last = next(reversed(center.jobs.values()), None)
        self.path = QLineEdit(str(Path(last.folder).parent if last else default_path))
        self.path.setCursorPosition(0)
        self.path.setToolTip(self.path.text())
        self.path.textChanged.connect(self.path.setToolTip)
        line(left, self.path, button("浏览", self.browse)).setStretch(0, 1)
        left.addWidget(label("每部作品独立建目录，同名目录自动编号", "muted"))
        left.addSpacing(8)
        start = button("  加入下载队列", self.submit, "primary", "download")
        start.setFixedHeight(44)
        start.setToolTip("Ctrl + Enter")
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.submit)
        left.addWidget(start)

        right = QFrame()
        right.setObjectName("sheet")
        body.addWidget(right, 1)
        panel = QVBoxLayout(right)
        panel.setContentsMargins(20, 16, 20, 12)
        panel.setSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索编号或标题")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(210)
        self.search.addAction(icon("find"), QLineEdit.LeadingPosition)
        line(panel, label("下载记录", "h2"), None, self.search)
        self.tabs = QButtonGroup(self)
        tabs = line(panel)
        for i, name in enumerate(["全部", "队列", "已完成", "失败"]):
            tab = button(name, self.filter_rows, "tab")
            tab.setCheckable(True)
            self.tabs.addButton(tab, i)
            tab.setChecked(i == 0)
            tabs.addWidget(tab)
        tabs.addStretch()
        self.bulk = button("全部暂停", self.batch_action, "tool")
        tabs.addWidget(self.bulk)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        holder = QWidget()
        self.listing = QVBoxLayout(holder)
        self.listing.setContentsMargins(0, 0, 0, 0)
        self.listing.setSpacing(0)
        self.listing.addStretch()
        self.scroll.setWidget(holder)
        panel.addWidget(self.scroll, 1)
        self.empty = QWidget()
        empty_box = QVBoxLayout(self.empty)
        empty_box.addStretch()
        glyph = label()
        glyph.setPixmap(icon("inbox", "#449886").pixmap(54))
        empty_box.addWidget(glyph, 0, Qt.AlignCenter)
        self.empty_title = label("", "h2")
        self.empty_note = label("", "note")
        empty_box.addSpacing(8)
        empty_box.addWidget(self.empty_title, 0, Qt.AlignCenter)
        empty_box.addWidget(self.empty_note, 0, Qt.AlignCenter)
        empty_box.addStretch()
        panel.addWidget(self.empty, 1)
        self.search.textChanged.connect(self.filter_rows)
        self.summary = label("", "muted")
        self.notice = label("关闭窗口会暂停未完成的任务", "muted")
        footer = line(outer, self.notice, None, self.summary)
        footer.setContentsMargins(24, 0, 24, 12)
        self.refresh(set(center.jobs))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(180)

    def about(self):
        QMessageBox.about(
            self, APP_NAME,
            f"<b>{APP_NAME} {__version__}</b><p>本地下载与图片导出工具</p>"
            '<p>下载功能依赖 <a href="https://github.com/hect0x7/JMComic-Crawler-Python">'
            'JMComic-Crawler-Python</a> 2.7.19，作者 hect0x7，采用 MIT 许可。</p>'
            '<p><a href="https://github.com/finder1236456/JMComicDownload">项目主页</a></p>',
        )

    def paste(self):
        self.input.appendPlainText(QApplication.clipboard().text().strip())

    def count_input(self):
        try:
            self.counter.setText(f"已识别 {len(parse_ids(self.input.toPlainText()))} 部作品")
        except ValueError:
            self.counter.setText("请检查输入格式" if self.input.toPlainText().strip() else "支持批量添加，自动去重")

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "选择保存目录", self.path.text())
        if path:
            self.path.setText(str(Path(path)))

    def submit(self):
        try:
            added, skipped = self.center.add(self.input.toPlainText(), self.path.text(),
                                             [k for k, b in self.choices.items() if b.isChecked()])
        except (ValueError, OSError, RuntimeError) as exc:
            QMessageBox.warning(self, "无法添加任务", str(exc))
            self.refresh(set(self.center.jobs))
            return
        self.input.clear()
        self.tabs.button(0).setChecked(True)
        self.search.clear()
        self.notice.setText(f"已添加 {len(added)} 部作品" +
                            (f"，跳过 {skipped} 个未完成的重复任务" if skipped else ""))
        self.refresh({j.key for j in added})
        self.scroll.verticalScrollBar().setValue(0)

    def action(self, job, op):
        if op == "remove":
            if QMessageBox.question(self, "移除记录", f"移除 JM{job.aid} 的记录？本地文件将保留。") != QMessageBox.Yes:
                return
            self.rows.pop(job.key).deleteLater()
        self.center.action(job.key, op)
        self.refresh({job.key} if op != "remove" else set())

    def batch_action(self):
        state, operation = self.bulk_action
        for job in self.center.jobs.values():
            if job.state in state:
                self.center.action(job.key, operation)
        self.refresh(set(self.center.jobs))

    def poll(self):
        changed = self.center.tick()
        if changed:
            self.refresh(changed)

    def refresh(self, changed):
        for key in self.center.jobs:
            if key in changed:
                job = self.center.jobs[key]
                if key not in self.rows:
                    self.rows[key] = TaskRow(job, self.action)
                else:
                    self.rows[key].refresh(job)
        current = [j.key for j in self.center.jobs.values() if j.state in ACTIVE]
        history = [j.key for j in reversed(self.center.jobs.values()) if j.state not in ACTIVE]
        if current + history != self.order:
            self.order = current + history
            for position, key in enumerate(self.order):
                self.listing.insertWidget(position, self.rows[key])
        self.filter_rows()

    def filter_rows(self):
        query = self.search.text().strip().casefold()
        states = [set(STATES), ACTIVE | {"paused"}, {"done"}, {"failed"}]
        current = self.tabs.checkedId()
        jobs = self.center.jobs.values()
        shown = 0
        for j in jobs:
            if j.key not in self.rows:
                continue
            visible = j.state in states[current] and query in f"jm{j.aid} {j.title}".casefold()
            self.rows[j.key].setVisible(visible)
            shown += int(visible)
        self.empty.setVisible(not shown)
        self.scroll.setVisible(bool(shown))
        self.empty_title.setText("还没有下载记录" if not jobs else "没有匹配的任务")
        self.empty_note.setText("从左侧添加作品，下载进度将显示在这里" if not jobs else "可以切换分类或修改搜索条件")
        counts = [sum(j.state in group for j in jobs) for group in states]
        self.summary.setText(f"共 {counts[0]} 项    ·    队列 {counts[1]}    ·    已完成 {counts[2]}    ·    失败 {counts[3]}")
        running = {"running", "queued"}
        if current == 3:
            text, self.bulk_action = "全部重试", ({"failed"}, "resume")
        elif any(j.state in running for j in jobs):
            text, self.bulk_action = "全部暂停", (running, "pause")
        else:
            text, self.bulk_action = "全部继续", ({"paused"}, "resume")
        self.bulk.setText(text)
        self.bulk.setVisible(current != 2 and not query and any(j.state in self.bulk_action[0] for j in jobs))

    def closeEvent(self, event):
        self.timer.stop()
        self.center.close()
        event.accept()
