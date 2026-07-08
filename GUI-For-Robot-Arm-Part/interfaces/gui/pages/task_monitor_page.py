"""
任务监控页
- 表格展示所有机械臂的当前任务与执行进度
- 状态变更日志（记录 change_status / 故障模拟操作）
- 进度数据来自 GUI 层 TaskSimulator，状态来自 StatusManager.get_status
"""
from datetime import datetime
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QTextEdit, QGroupBox
)
from PyQt5.QtCore import Qt, QTimer

from .. import state as gui_state


class TaskMonitorPage(QWidget):
    """任务监控：任务进度表 + 操作日志"""

    def __init__(self, status_manager=None, task_simulator=None, parent=None):
        super().__init__(parent)
        self.sm = status_manager
        self.task_sim = task_simulator
        self.arm_list: list = []
        self._build_ui()
        self._start_timer()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("任务监控")
        title.setObjectName("PageHeader")
        desc = QLabel("各机械臂当前任务与执行进度 · 状态来自 StatusManager.get_status · 进度来自 GUI 任务模拟器")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        body = QVBoxLayout()
        body.setContentsMargins(24, 8, 24, 8)
        body.setSpacing(12)

        # ---- 任务进度表 ----
        table_box = QGroupBox("任务进度总览")
        t_layout = QVBoxLayout()
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["机械臂", "当前状态", "当前任务", "执行进度", "进度%"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        t_layout.addWidget(self.table)
        table_box.setLayout(t_layout)
        body.addWidget(table_box, 1)

        # ---- 操作日志 ----
        log_box = QGroupBox("操作日志")
        l_layout = QVBoxLayout()
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        l_layout.addWidget(self.log_view)
        log_bar = QHBoxLayout()
        self.clear_log_btn = QPushButton("清空日志")
        self.clear_log_btn.clicked.connect(lambda: self.log_view.clear())
        log_bar.addStretch()
        log_bar.addWidget(self.clear_log_btn)
        l_layout.addLayout(log_bar)
        log_box.setLayout(l_layout)
        body.addWidget(log_box, 1)

        layout.addLayout(body, 1)

    def _start_timer(self):
        self.timer = QTimer(self)
        self.timer.setInterval(800)
        self.timer.timeout.connect(self._refresh)
        self.timer.start()

    def set_arm_list(self, arm_list: list):
        self.arm_list = arm_list

    def _refresh(self):
        """刷新任务进度表"""
        if not self.arm_list:
            return
        self.table.setRowCount(len(self.arm_list))
        for i, (arm_id, info) in enumerate(self.arm_list):
            # 状态
            if self.sm:
                try:
                    status = self.sm.get_status(arm_id, timeout_sec=0.2) or "OFFLINE"
                except Exception:
                    status = "OFFLINE"
            else:
                status = "OFFLINE"
            if gui_state.get_fault(arm_id):
                status = "FAULT"
            # 任务与进度
            task, prog = ("--", 0)
            if self.task_sim:
                task, prog = self.task_sim.get_task(arm_id)

            self.table.setItem(i, 0, QTableWidgetItem(arm_id))
            self.table.setItem(i, 1, QTableWidgetItem(status))
            self.table.setItem(i, 2, QTableWidgetItem(task))
            self.table.setItem(i, 3, QTableWidgetItem("█" * (prog // 10) + "░" * (10 - prog // 10)))
            self.table.setItem(i, 4, QTableWidgetItem(f"{prog}%"))

    def append_log(self, arm_id: str, action: str):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_view.append(f"[{ts}] {arm_id}  {action}")

    def close(self):
        self.timer.stop()
