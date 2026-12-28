"""Windows desktop application. GUI owns state and persists changes before submission."""

import ctypes, math, os, time, sys, subprocess, logging
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from logging.handlers import RotatingFileHandler
from PySide6.QtCore import Qt, QTimer, QLockFile
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QLineEdit,
    QPushButton,
    QComboBox,
    QCheckBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QMessageBox,
    QFileDialog,
    QDialog,
    QFormLayout,
    QDialogButtonBox,
    QPlainTextEdit,
    QProgressBar,
)
from config import APP_DATA_DIR, load_config, MODELS
from engine import (
    Queue,
    Account,
    protect,
    reveal,
    convert,
    READY,
    BUSY,
    WAIT,
    SKIP,
    DONE,
    FAIL,
)

FILE = APP_DATA_DIR / "queue-110.json"
COLORS = {
    READY: "#64748b",
    BUSY: "#2263dd",
    DONE: "#008765",
    WAIT: "#bc6600",
    FAIL: "#c93542",
    SKIP: "#8592a6",
}
STYLE = """
QWidget{font:14px "Microsoft YaHei UI","Noto Sans CJK SC";color:#233550;background:#f4f7fc}
QWidget#side,QLabel#brand,QLabel#tile,QTableWidget,QPlainTextEdit,QLineEdit,QComboBox{background:white}
QLabel#brand{font-size:19px;font-weight:700;color:#215cdb;padding:16px 3px}
QLabel#title{font-size:23px;font-weight:bold;padding:5px 0}
QLabel#tile{border-radius:9px;padding:10px 14px}
QLabel#hint{color:#5e7290}
QPushButton,QLineEdit,QComboBox{background:white;border:1px solid #d7e1ef;border-radius:6px;padding:8px 12px}
QPushButton:hover{background:#e8f0ff;color:#1752cb}
QPushButton#action{background:#2162df;color:white;border:1px solid #2162df;font-weight:bold}
QPushButton#action:hover{background:#114abc}
QPushButton:disabled,QPushButton#action:disabled{background:#edf1f6;color:#8b99ac;border-color:#e1e7f0}
QPushButton#nav{text-align:left;border:0;padding:13px;font-size:15px}
QPushButton#nav:checked{background:#e9f1ff;color:#1556cd;font-weight:bold}
QTableWidget,QPlainTextEdit{border:1px solid #e0e7f2;border-radius:8px;selection-background-color:#dceaff;selection-color:#143761;alternate-background-color:#f9fbfe}
QTableWidget::item{padding:4px}
QHeaderView::section{background:#edf3fc;border:0;color:#47607f;padding:9px;text-align:left}
QProgressBar{border:0;border-radius:3px;background:#dde7f7;max-height:6px}
QProgressBar::chunk{background:#2368e8;border-radius:3px}
QCheckBox{padding:4px}
"""


def label(text, name="hint"):
    w = QLabel(text)
    w.setObjectName(name)
    return w


def button(text, fn, name=""):
    w = QPushButton(text)
    w.setObjectName(name)
    w.clicked.connect(lambda checked=False: fn())
    return w


def combo(items):
    w = QComboBox()
    w.addItems(items)
    return w


def row(layout, *items):
    line = QHBoxLayout()
    layout.addLayout(line)
    for w in items:
        if w is None:
            line.addStretch()
        else:
            line.addWidget(w)


def table(headers, widths, stretch=0):
    w = QTableWidget(0, len(headers))
    w.setHorizontalHeaderLabels(headers)
    w.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.setSelectionBehavior(QAbstractItemView.SelectRows)
    w.verticalHeader().hide()
    w.setShowGrid(False)
    w.setAlternatingRowColors(True)
    w.verticalHeader().setDefaultSectionSize(36)
    for i, n in enumerate(widths):
        w.setColumnWidth(i, n)
    w.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    w.horizontalHeader().setMinimumSectionSize(62)
    return w


def fill(w, i, values):
    for j, v in enumerate(values):
        v = str(v)
        item = w.item(i, j)
        if not item:
            item = QTableWidgetItem()
            w.setItem(i, j, item)
        if item.text() != v:
            item.setText(v)
            item.setToolTip(v)
            item.setForeground(QColor(COLORS.get(v, "#253957")))


def clock(t):
    return time.strftime("%m-%d %H:%M:%S", time.localtime(t))


def warn(msg):
    QMessageBox.warning(None, "提示", str(msg))


def ask(msg):
    return (
        QMessageBox.question(
            None, "请确认", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        == QMessageBox.Yes
    )


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PaddleOCR  ·  PDF 转 Markdown    1.2.0")
        self.resize(1210, 770)
        self.setMinimumSize(1010, 640)
        self.setAcceptDrops(True)
        self.pool = ThreadPoolExecutor(max_workers=32)
        self.calls = {}
        self.history = []
        self.power = False
        self.off_at = 0
        self.dirty = True
        self.ticking = False
        self.last_refresh = 0
        cfg = load_config()
        if FILE.exists():
            self.q = Queue.load(FILE)
        else:
            self.q = Queue(cfg["output_dir"])
            self.q.options = {
                k: cfg[k]
                for k in (
                    "model",
                    "prettify_markdown",
                    "use_chart_recognition",
                    "download_images",
                )
            }
        q = self.q
        # Preserve unfinished batches and subsequent explicit model choices.
        if (not q.vl18_checked
                and q.options["model"] == "PaddleOCR-VL-1.6"
                and all(b.state in (DONE, SKIP) for b in q.books)):
            q.options["model"] = MODELS[0]
        q.vl18_checked = True
        main = QWidget()
        self.setCentralWidget(main)
        frame = QHBoxLayout(main)
        frame.setContentsMargins(0, 0, 0, 0)
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(155)
        nav = QVBoxLayout(side)
        nav.setSpacing(9)
        nav.addWidget(label("  PaddleOCR", "brand"))
        frame.addWidget(side)
        self.stack = QStackedWidget()
        frame.addWidget(self.stack, 1)
        self.nav = []
        for i, (title, build) in enumerate(
            zip(
                ["OCR 任务", "API 管理", "参数设置", "运行日志"],
                [self.tasks, self.accounts, self.settings, self.logs],
            )
        ):
            btn = button(title, lambda i=i: self.goto(i), "nav")
            btn.setCheckable(True)
            self.nav.append(btn)
            nav.addWidget(btn)
            page = QWidget()
            col = QVBoxLayout(page)
            col.setContentsMargins(20, 18, 24, 20)
            col.setSpacing(13)
            col.addWidget(label(title, "title"))
            build(col)
            self.stack.addWidget(page)
        nav.addStretch()
        nav.addWidget(label("  v1.2.0", "tile"))
        self.goto(0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(300)
        if q.mode == "运行":
            self.log("系统", "上次运行意外中断，正在继续未完成任务")
        self.refresh()

    def goto(self, i):
        self.stack.setCurrentIndex(i)
        for n, w in enumerate(self.nav):
            w.setChecked(n == i)

    def tasks(self, c):
        self.tiles = [label("", "tile") for _ in range(6)]
        row(c, *self.tiles)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        c.addWidget(self.bar)
        self.live = label("", "tile")
        self.live.setWordWrap(True)
        self.live.setTextFormat(Qt.PlainText)
        c.addWidget(self.live)
        self.filter = combo(["全部状态", *COLORS])
        self.filter.currentIndexChanged.connect(self.refresh)
        row(
            c,
            button(
                "添加 PDF",
                lambda: self.add(
                    QFileDialog.getOpenFileNames(
                        self, "选择书籍", "", "PDF (*.pdf *.PDF)"
                    )[0]
                ),
                "action",
            ),
            button(
                "添加文件夹",
                lambda: self.add(
                    [QFileDialog.getExistingDirectory(self, "选择文件夹")]
                ),
            ),
            button("移除选中", self.remove),
            button("清空", self.clear),
            None,
            self.filter,
        )
        self.grid = table(
            ["文件名", "大小", "状态", "账号", "重试", "耗时", "结果 / 原因"],
            [220, 91, 94, 105, 70, 84, 206],
        )
        self.grid.cellDoubleClicked.connect(self.details)
        c.addWidget(self.grid, 1)
        self.status = label("")
        self.status.setTextFormat(Qt.PlainText)
        row(c, self.status, None, button("输出目录", self.open_dir))
        self.run = button("开始 OCR", self.begin, "action")
        self.pause = button("暂停", self.toggle)
        self.stop = button("停止", self.halt)
        self.now = button("立即重试", self.now_retry)
        self.retry = button("仅重试失败", lambda: self.begin(True))
        self.shutdown = QCheckBox("成功后关机")
        row(
            c,
            self.run,
            self.pause,
            self.stop,
            self.now,
            self.retry,
            None,
            self.shutdown,
        )

    def accounts(self, c):
        c.addWidget(
            label(
                "每个账号同时识别一本书。Token 使用当前 Windows 用户的 DPAPI 加密保存。"
            )
        )
        self.acc = table(
            ["账号", "状态", "下次尝试", "成功", "异常", "当前文件"],
            [128, 148, 166, 70, 70, 200],
            5,
        )
        self.acc.setSelectionMode(QAbstractItemView.SingleSelection)
        c.addWidget(self.acc, 1)
        row(
            c,
            button("添加账号", lambda: self.edit(True), "action"),
            button("编辑", self.edit),
            button("启用 / 停用", lambda: self.change("switch")),
            button("解除等待", lambda: self.change("reset")),
            button("删除", lambda: self.change("delete")),
            None,
        )
        c.addWidget(
            label("停用后会等当前书完成。解除等待会让账号在下一次调度时尝试真实任务。")
        )

    def settings(self, c):
        q = self.q
        self.folder = QLineEdit(q.folder)
        self.folder.setReadOnly(True)
        self.pick = button("选择目录", self.choose)
        row(c, label("输出位置"), self.folder, self.pick)
        self.model = combo(MODELS)
        self.model.setCurrentText(q.options["model"])
        row(c, label("共享模型"), self.model, None)
        self.checks = {}
        for k, title in [
            ("prettify_markdown", "优化 Markdown 排版"),
            ("use_chart_recognition", "识别图表"),
            ("download_images", "下载图片到本地"),
            ("awake", "运行及等待时阻止自动休眠，允许屏幕关闭"),
            ("resume", "异常退出后，下次打开自动继续未完成的书"),
        ]:
            w = QCheckBox(title)
            w.setChecked(q.options.get(k, getattr(q, k, False)))
            self.checks[k] = w
            c.addWidget(w)
        self.intervals = QLineEdit(", ".join(map(str, q.delays)))
        row(c, label("10 轮重试间隔（分钟）"), self.intervals)
        c.addWidget(
            label(
                "首次任务优先。已有同名 Markdown 直接跳过。额度不足会独立等待，不计入重试次数。"
            )
        )
        self.apply = button("保存设置", self.save_settings, "action")
        row(c, self.apply, None)
        c.addStretch()
        c.addWidget(label("开始 OCR 时也会保存设置。运行中请先停止任务再修改参数。"))

    def logs(self, c):
        self.category = combo(["全部", "系统", "提交", "成功", "异常", "账号"])
        self.category.currentIndexChanged.connect(self.show_logs)
        row(
            c,
            self.category,
            None,
            button("打开日志目录", lambda: os.startfile(str(APP_DATA_DIR))),
        )
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(2500)
        c.addWidget(self.console)

    def show_logs(self):
        self.console.setPlainText(
            "\n".join(
                s
                for k, s in self.history
                if self.category.currentIndex() == 0 or self.category.currentText() == k
            )
        )
        self.console.verticalScrollBar().setValue(
            self.console.verticalScrollBar().maximum()
        )

    def log(self, k, s):
        text = f"{clock(time.time())}   [{k}]   {s}"
        logging.getLogger("batch").info(text)
        self.history.append((k, text))
        if len(self.history) > 3000:
            del self.history[:500]
        if self.category.currentIndex() == 0 or self.category.currentText() == k:
            self.console.appendPlainText(text)

    def persist(self):
        self.dirty = True
        try:
            self.q.save(FILE)
            return True
        except OSError as e:
            self.q.mode = "暂停" if self.active() else "空闲"
            warn(f"任务保存失败，请检查存储空间和权限。{e}")
            return False

    def active(self):
        return self.q.mode in ("运行", "暂停", "停止中") or bool(self.calls)

    def edit(self, new=False):
        i = self.acc.currentRow()
        if not new and i < 0:
            return warn("请选择账号")
        a = Account(f"API-{len(self.q.accounts)+1:02}") if new else self.q.accounts[i]
        if a.name in self.calls:
            return warn("请等待该账号完成当前书籍")
        d = QDialog(self)
        d.setWindowTitle("添加账号" if new else "修改账号")
        d.setMinimumWidth(435)
        f = QFormLayout(d)
        name = QLineEdit(a.name)
        key = QLineEdit()
        key.setEchoMode(QLineEdit.Password)
        key.setPlaceholderText("请输入 Token" if new else "留空保留原 Token")
        f.addRow("账号名称", name)
        f.addRow("API Token", key)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(d.accept)
        box.rejected.connect(d.reject)
        f.addRow(box)
        accepted = d.exec()
        d.deleteLater()
        if not accepted:
            return
        n = name.text().strip()
        t = key.text().strip()
        if a.name in self.calls:
            return warn("账号开始执行任务，请稍后再改")
        if not n or (new and not t) or len(n) > 24:
            return warn("名称需为 1–24 个字符，新增账号需要 Token")
        for other in self.q.accounts:
            if other is a:
                continue
            if other.name.casefold() == n.casefold():
                return warn("账号名称重复")
            if t:
                try:
                    duplicate = reveal(other.cipher) == t
                except Exception:
                    continue
                if duplicate:
                    return warn("Token 已存在")
        if t:
            if t == n:
                return warn("请使用独立的账号名称")
            try:
                a.cipher = protect(t)
            except Exception:
                return warn("Windows 加密失败，未保存。请确认已安装 pywin32。")
            a.reset()
        a.name = n
        if new:
            self.q.accounts.append(a)
        self.persist()
        self.refresh()

    def change(self, what):
        i = self.acc.currentRow()
        if i < 0:
            return warn("请选择账号")
        a = self.q.accounts[i]
        if what == "switch":
            a.enabled = not a.enabled
        elif what == "reset":
            a.reset()
        else:
            if a.name in self.calls:
                return warn("账号正在识别")
            if ask("确定删除该账号和本地保存的 Token？"):
                if a.name in self.calls:
                    return warn("账号已开始识别，请完成后删除")
                self.q.accounts.remove(a)
        self.persist()
        self.refresh()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "输出目录", self.folder.text())
        if path:
            self.folder.setText(path)

    def open_dir(self):
        p = Path(self.q.folder)
        try:
            p.mkdir(parents=True, exist_ok=True)
            os.startfile(str(p))
        except OSError as e:
            warn(e)

    def save_settings(self):
        q = self.q
        try:
            values = [
                int(v.strip())
                for v in self.intervals.text().replace("，", ",").split(",")
            ]
            if len(values) != 10 or not all(1 <= v <= 1440 for v in values):
                raise ValueError()
        except ValueError:
            warn("请用逗号分隔 10 个整数，每项 1–1440 分钟")
            return False
        path = Path(self.folder.text())
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            warn(e)
            return False
        if str(path) != q.folder:
            q.folder = str(path)
            for b in q.books:
                b.out = str(path / Path(b.out).name)
                b.state = READY
                b.detail = ""
                b.attempt = 0
        q.delays = values
        if self.model.currentText() != q.options["model"]:
            for a in q.accounts:
                if a.reason != "认证异常":
                    a.reset()
        q.options["model"] = self.model.currentText()
        for k, w in self.checks.items():
            if k in q.options:
                q.options[k] = w.isChecked()
            else:
                setattr(q, k, w.isChecked())
        ok = self.persist()
        if ok:
            self.statusBar().showMessage("设置已保存", 3000)
        return ok

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add([u.toLocalFile() for u in e.mimeData().urls()])
        e.acceptProposedAction()

    def add(self, items):
        paths = []
        for s in items:
            if not s:
                continue
            p = Path(s)
            if p.is_dir():
                paths.extend(
                    sorted(f for f in p.rglob("*") if f.suffix.lower() == ".pdf")
                )
            else:
                paths.append(p)
        if not paths:
            return
        self.cancel_off()
        n = len(self.q.books)
        try:
            self.q.add(paths)
        except OSError as e:
            warn(e)
        self.log("系统", f"新增 {len(self.q.books)-n} 本，重复路径已忽略")
        self.filter.setCurrentIndex(0)
        self.goto(0)
        self.persist()
        self.refresh()

    def remove(self):
        indices = {x.row() for x in self.grid.selectionModel().selectedRows()}
        self.q.books = [
            b
            for i, b in enumerate(self.q.books)
            if i not in indices or (self.active() and (b.state != READY or b.owner))
        ]
        self.persist()
        self.refresh()

    def clear(self):
        if self.active():
            return warn("请先停止任务")
        if ask("清空列表？已保存的文件会保留。"):
            self.q.books.clear()
            self.persist()
            self.refresh()

    def details(self, i, j):
        b = self.q.books[i]
        m = QMessageBox(self)
        m.setWindowTitle("任务详情")
        m.setTextFormat(Qt.PlainText)
        m.setText(f"{b.path}\n\n{b.out}\n\n{b.state}   {b.detail}")
        src = m.addButton("打开 PDF", QMessageBox.ActionRole)
        dst = m.addButton("打开 Markdown", QMessageBox.ActionRole)
        dst.setEnabled(Path(b.out).is_file())
        m.addButton(QMessageBox.Close)
        m.exec()
        m.deleteLater()
        try:
            if m.clickedButton() is src:
                os.startfile(b.path)
            elif m.clickedButton() is dst:
                os.startfile(b.out)
        except OSError as e:
            warn(e)

    def begin(self, failed=False):
        if self.active():
            return
        if not self.q.books:
            return warn("请添加 PDF")
        if failed and not any(b.state == FAIL for b in self.q.books):
            return warn("没有最终失败的任务")
        if failed and Path(self.folder.text()) != Path(self.q.folder):
            return warn("输出目录已改变，请保存设置后重新开始 OCR")
        if not any(a.enabled and a.reason != "认证异常" for a in self.q.accounts):
            self.goto(1)
            return warn("请先添加或启用有效账号")
        if self.shutdown.isChecked() and not ask(
            "无失败且有新结果时将倒计时 90 秒后关机。已保存其他工作并确认启用？"
        ):
            self.shutdown.setChecked(False)
        if not self.save_settings():
            return
        self.cancel_off()
        self.q.begin(failed)
        self.log("系统", "仅重试失败文件" if failed else "开始批量识别")
        self.persist()
        self.refresh()

    def toggle(self):
        self.q.mode = "暂停" if self.q.mode == "运行" else "运行"
        self.persist()
        self.refresh()

    def halt(self):
        if self.off_at:
            self.cancel_off()
            return
        self.shutdown.setChecked(False)
        self.q.mode = "停止中" if self.calls else "已停止"
        self.log("系统", "停止领取新书，已提交任务将继续至返回")
        self.persist()
        self.refresh()

    def now_retry(self):
        if self.q.due:
            self.q.due = time.time() - 1

    def cancel_off(self):
        if self.off_at:
            self.off_at = 0
            self.shutdown.setChecked(False)
            self.log("系统", "关机已取消")
            self.dirty = True

    def set_power(self, on):
        if on != self.power and os.name == "nt":
            if not ctypes.windll.kernel32.SetThreadExecutionState(
                ctypes.c_uint(0x80000001 if on else 0x80000000)
            ):
                self.log("异常", "Windows 未接受电源请求")
                return
            self.power = on

    def tick(self):
        # Modal dialogs can process timer events before a dispatch is complete.
        if self.ticking:
            return
        self.ticking = True
        try:
            self._tick()
        finally:
            self.ticking = False

    def _tick(self):
        q = self.q
        now = time.time()
        if self.off_at:
            if not self.shutdown.isChecked():
                self.cancel_off()
            elif now >= self.off_at:
                self.off_at = 0
                self.shutdown.setChecked(False)
                if os.name == "nt":
                    ret = subprocess.call(
                        [
                            str(
                                Path(os.environ["SystemRoot"])
                                / "System32"
                                / "shutdown.exe"
                            ),
                            "/s",
                            "/t",
                            "0",
                        ]
                    )
                    if ret:
                        self.log("异常", "关机命令未成功")
        for name, (future, a, b) in list(self.calls.items()):
            if not future.done():
                continue
            del self.calls[name]
            try:
                kind, detail = future.result()
            except Exception as e:
                kind, detail = "retry", type(e).__name__
            q.finish(a, b, kind, detail, now)
            self.log(
                "成功" if kind in ("ok", "skip") else "异常",
                f"{name} · {Path(b.path).name} · {b.state} · {detail}",
            )
            if a.reason:
                self.log(
                    "账号",
                    f"{name} · {a.reason} "
                    + (clock(a.until) if a.until else "请更新 Token"),
                )
            self.persist()
        if q.mode == "停止中" and not self.calls:
            q.mode = "已停止"
            self.persist()
        if q.mode == "运行":
            prev = q.due
            old_message = q.message
            pairs = q.dispatch(now)
            if old_message != q.message:
                self.dirty = True
            if pairs:
                if self.persist():
                    for i, (a, b) in enumerate(pairs):
                        try:
                            f = self.pool.submit(
                                convert, a.cipher, b.path, b.out, q.options.copy()
                            )
                        except RuntimeError:
                            for _, pending in pairs[i:]:
                                pending.state, pending.owner = READY, ""
                            q.mode = "暂停"
                            self.persist()
                            self.log("异常", "线程池提交失败，未领取任务已退回，调度暂停")
                            break
                        self.calls[a.name] = (f, a, b)
                        self.log(
                            "提交",
                            f"{a.name} · {Path(b.path).name} · "
                            + (f"重试 {b.attempt}" if b.attempt else "首次"),
                        )
                else:
                    for a, b in pairs:
                        b.state, b.owner = READY, ""
            elif q.mode == "完成":
                bad = sum(b.state == FAIL for b in q.books)
                self.log("系统", f"任务结束，最终失败 {bad} 本")
                if (
                    self.persist()
                    and self.shutdown.isChecked()
                    and not bad
                    and sum(a.ok for a in q.accounts)
                ):
                    self.off_at = now + 90
                    self.goto(0)
                else:
                    self.shutdown.setChecked(False)
            elif prev != q.due:
                self.log("系统", q.message)
                self.persist()
        self.set_power(q.awake and (q.mode == "运行" or bool(self.calls)))
        if self.dirty or (
            now - self.last_refresh >= 1
            and (self.active() or self.off_at or any(a.until for a in q.accounts))
        ):
            self.refresh()

    def refresh(self, *args):
        q = self.q
        now = time.time()
        self.last_refresh = now
        self.dirty = False
        active = self.active()
        counts = {k: 0 for k in COLORS}
        self.grid.setRowCount(len(q.books))
        self.grid.setUpdatesEnabled(False)
        for i, b in enumerate(q.books):
            counts[b.state] += 1
            hidden = (
                self.filter.currentIndex() != 0 and self.filter.currentText() != b.state
            )
            if self.grid.isRowHidden(i) != hidden:
                self.grid.setRowHidden(i, hidden)
            elapsed = int(now - b.started) if b.state == BUSY else b.seconds
            fill(
                self.grid,
                i,
                [
                    Path(b.path).name,
                    f"{b.size/1048576:.1f} MB",
                    b.state,
                    b.owner or "—",
                    f"{b.attempt}/10",
                    f"{elapsed//60}:{elapsed%60:02}",
                    b.detail or "—",
                ],
            )
        self.grid.setUpdatesEnabled(True)
        for tile, k in zip(self.tiles, ["总任务", DONE, SKIP, BUSY, WAIT, FAIL]):
            tile.setText(
                f'<span style="color:#637791">{k}</span><br><b style="font-size:22px;color:{COLORS.get(k,"#153464")}">{counts.get(k,len(q.books))}</b>'
            )
        self.bar.setRange(0, max(1, len(q.books)))
        self.bar.setValue(counts[DONE] + counts[SKIP] + counts[FAIL])
        self.acc.setRowCount(len(q.accounts))
        lines = []
        for i, a in enumerate(q.accounts):
            job = self.calls.get(a.name)
            title = Path(job[2].path).name if job else ""
            state = (
                BUSY
                if job
                else (
                    "已停用"
                    if not a.enabled
                    else a.reason if a.reason == "认证异常" or a.until > now else "就绪"
                )
            )
            fill(
                self.acc,
                i,
                [
                    a.name,
                    state,
                    clock(a.until) if a.until > now else "—",
                    a.ok,
                    a.errors,
                    title,
                ],
            )
            lines.append(
                f"{a.name}  ·  {state}   {title[:22]}   成功 {a.ok} / 异常 {a.errors}"
            )
        self.live.setText(
            "      ".join(lines[:2])
            + (f"   等 {len(lines)} 个账号" if len(lines) > 2 else "")
            if lines
            else "请在「API 管理」添加账号，然后拖入 PDF 或文件夹"
        )
        self.status.setText(
            f"{q.mode}    "
            + (
                q.message
                if q.mode == "运行" and q.message
                else f"待识别 {counts[READY]} 本   ·   双击查看详情   ·   支持拖入文件夹"
            )
        )
        if self.off_at:
            self.status.setText(
                f"将在 {math.ceil(self.off_at-now)} 秒后关机，请保存其他工作"
            )
        for w in [
            self.run,
            self.apply,
            self.pick,
            self.model,
            self.intervals,
            *self.checks.values(),
        ]:
            w.setEnabled(not active and not self.off_at)
        self.shutdown.setEnabled(not active)
        self.pause.setEnabled(q.mode in ("运行", "暂停"))
        self.pause.setText("继续" if q.mode == "暂停" else "暂停")
        self.stop.setEnabled(active or bool(self.off_at))
        self.stop.setText("取消关机" if self.off_at else "停止")
        self.retry.setEnabled(not active and bool(counts[FAIL]) and not self.off_at)
        self.now.setEnabled(
            q.mode == "运行" and bool(q.due) and not self.calls and not counts[READY]
        )

    def closeEvent(self, e):
        if self.active() and not ask(
            "关闭后将停止调度，云端任务可能仍在运行。下次需手动开始，确定关闭？"
        ):
            e.ignore()
            return
        self.timer.stop()
        self.cancel_off()
        was_active = self.active()
        self.q.mode = "空闲"
        if not self.persist():
            if was_active:
                self.q.mode = "暂停"
            self.timer.start()
            self.refresh()
            e.ignore()
            return
        self.set_power(False)
        self.pool.shutdown(wait=False, cancel_futures=True)
        e.accept()
        if self.calls:
            os._exit(0)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    lock = QLockFile(str(APP_DATA_DIR / "batch-110.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        return warn("已有实例运行，或无法写入用户数据目录")
    logger = logging.getLogger("batch")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(
        RotatingFileHandler(
            APP_DATA_DIR / "batch.log", maxBytes=4000000, backupCount=3, encoding="utf8"
        )
    )
    try:
        w = App()
    except Exception as exc:
        warn(
            f"启动失败，未覆盖任务记录。请检查 {FILE} 或备份后移走该文件。{type(exc).__name__}"
        )
        raise
    w.show()
    app.exec()
