"""PySide6 主窗口：任务列表 + 日志视图 + 队列控制。"""
from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QLabel,
)

from tasks import Task, TaskStore, STATUS_LABELS, STATUS_RUNNING, STATUS_BLOCKED
from controller import QueueController

APP_DIR = Path(__file__).resolve().parent

COLUMNS = ["标题", "状态", "重试", "更新时间", "工作目录"]


class TaskDialog(QDialog):
    """新增/编辑任务对话框。"""

    def __init__(self, parent=None, task: Task = None):
        super().__init__(parent)
        self.setWindowTitle("编辑任务" if task else "新增任务")
        self.resize(560, 480)

        self.title_edit = QLineEdit(task.title if task else "")
        self.workdir_edit = QLineEdit(task.workdir if task else "")
        browse_btn = QPushButton("浏览...")
        browse_btn.clicked.connect(self._browse)
        workdir_row = QHBoxLayout()
        workdir_row.addWidget(self.workdir_edit, 1)
        workdir_row.addWidget(browse_btn)

        self.max_turns_spin = QSpinBox()
        self.max_turns_spin.setRange(1, 2000)
        self.max_turns_spin.setValue(task.max_turns if task else 200)

        self.prompt_edit = QPlainTextEdit(task.prompt if task else "")
        self.prompt_edit.setPlaceholderText("描述要让 Claude 完成的任务，越具体越好…")

        form = QFormLayout()
        form.addRow("标题", self.title_edit)
        form.addRow("工作目录", workdir_row)
        form.addRow("最大轮数", self.max_turns_spin)
        form.addRow("任务描述", self.prompt_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择工作目录", self.workdir_edit.text())
        if d:
            self.workdir_edit.setText(d)

    def _accept(self):
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "提示", "请填写标题")
            return
        workdir = self.workdir_edit.text().strip()
        if not workdir or not Path(workdir).is_dir():
            QMessageBox.warning(self, "提示", "请选择有效的工作目录")
            return
        if not self.prompt_edit.toPlainText().strip():
            QMessageBox.warning(self, "提示", "请填写任务描述")
            return
        self.accept()

    def values(self) -> dict:
        return {
            "title": self.title_edit.text().strip(),
            "workdir": self.workdir_edit.text().strip(),
            "max_turns": self.max_turns_spin.value(),
            "prompt": self.prompt_edit.toPlainText().strip(),
        }


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Claude TODO 队列")
        self.resize(1100, 700)

        self.store = TaskStore(APP_DIR / "tasks.json")
        self.controller = QueueController(self.store, APP_DIR / "logs")
        self.controller.log.connect(self._append_log)
        self.controller.tasks_changed.connect(self._refresh)
        self.controller.state_changed.connect(
            lambda s: self.statusBar().showMessage(s))

        # ---- 左侧：任务表 + 按钮 ----
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.doubleClicked.connect(lambda _idx: self._edit_task())

        btn_defs = [
            ("新增", self._add_task),
            ("编辑", self._edit_task),
            ("删除", self._delete_task),
            ("上移", lambda: self._move(-1)),
            ("下移", lambda: self._move(1)),
            ("重置失败", self._reset_failed),
            ("打开日志目录", self._open_log_dir),
        ]
        btn_col = QVBoxLayout()
        for text, fn in btn_defs:
            b = QPushButton(text)
            b.clicked.connect(fn)
            btn_col.addWidget(b)
        btn_col.addStretch(1)

        left = QVBoxLayout()
        left.addWidget(self.table, 1)
        left_w = QWidget()
        left_w.setLayout(left)

        left_panel = QHBoxLayout()
        left_panel.addWidget(left_w, 1)
        left_panel.addLayout(btn_col)
        left_panel_w = QWidget()
        left_panel_w.setLayout(left_panel)

        # ---- 右侧：日志 + 队列控制 ----
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(20000)

        self.start_btn = QPushButton("▶ 开始队列")
        self.start_btn.clicked.connect(self.controller.start)
        self.stop_btn = QPushButton("■ 停止队列")
        self.stop_btn.clicked.connect(self.controller.stop)
        self.stop_btn.setEnabled(False)
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(self.log_view.clear)

        run_row = QHBoxLayout()
        run_row.addWidget(self.start_btn)
        run_row.addWidget(self.stop_btn)
        run_row.addWidget(clear_btn)
        run_row.addStretch(1)

        right = QVBoxLayout()
        right.addWidget(QLabel("执行日志"))
        right.addWidget(self.log_view, 1)
        right.addLayout(run_row)
        right_w = QWidget()
        right_w.setLayout(right)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left_panel_w)
        splitter.addWidget(right_w)
        splitter.setSizes([520, 580])
        self.setCentralWidget(splitter)

        self.statusBar().showMessage("就绪")
        self.controller.log.connect(self._update_buttons)
        self._refresh()

    # ------------------------------------------------------------------
    # 任务操作
    # ------------------------------------------------------------------
    def _selected_task(self) -> Task | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return self.store.get(item.data(Qt.UserRole)) if item else None

    def _add_task(self):
        dlg = TaskDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.store.add(Task(**dlg.values()))
            self._refresh()

    def _edit_task(self):
        task = self._selected_task()
        if not task:
            return
        if task.status in (STATUS_RUNNING, STATUS_BLOCKED):
            QMessageBox.warning(self, "提示", "任务正在执行或等待额度重置，请先停止队列再编辑")
            return
        dlg = TaskDialog(self, task)
        if dlg.exec() == QDialog.Accepted:
            for k, v in dlg.values().items():
                setattr(task, k, v)
            task.touch()
            self.store.save()
            self._refresh()

    def _delete_task(self):
        task = self._selected_task()
        if not task:
            return
        if task.status in (STATUS_RUNNING, STATUS_BLOCKED):
            QMessageBox.warning(self, "提示", "任务正在执行或等待额度重置，请先停止队列再删除")
            return
        if QMessageBox.question(self, "确认", f"删除任务「{task.title}」？") == QMessageBox.Yes:
            self.store.remove(task.id)
            self._refresh()

    def _move(self, delta: int):
        task = self._selected_task()
        if task:
            self.store.move(task.id, delta)
            self._refresh()
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).data(Qt.UserRole) == task.id:
                    self.table.selectRow(row)
                    break

    def _reset_failed(self):
        n = self.store.reset_failed()
        self._append_log(f"已将 {n} 个失败任务重置为待执行")
        self._refresh()

    def _open_log_dir(self):
        subprocess.Popen(["explorer", str(APP_DIR / "logs")])

    # ------------------------------------------------------------------
    # 界面刷新
    # ------------------------------------------------------------------
    def _refresh(self):
        selected_id = None
        t = self._selected_task()
        if t:
            selected_id = t.id

        self.table.setRowCount(len(self.store.tasks))
        for row, task in enumerate(self.store.tasks):
            cells = [
                task.title,
                STATUS_LABELS.get(task.status, task.status),
                str(task.retries),
                task.updated_at,
                task.workdir,
            ]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 0:
                    item.setData(Qt.UserRole, task.id)
                if col == 1 and task.last_error:
                    item.setToolTip(task.last_error)
                self.table.setItem(row, col, item)
            if task.id == selected_id:
                self.table.selectRow(row)
        self._update_buttons()

    def _update_buttons(self):
        self.stop_btn.setEnabled(self.controller.active)
        self.start_btn.setEnabled(not self.controller.active)

    def _append_log(self, line: str):
        self.log_view.appendPlainText(line)

    # ------------------------------------------------------------------
    def closeEvent(self, event):
        if self.controller.active:
            ret = QMessageBox.question(
                self, "确认", "队列正在执行，关闭窗口将停止队列。确定关闭？")
            if ret != QMessageBox.Yes:
                event.ignore()
                return
            self.controller.stop()
        event.accept()
