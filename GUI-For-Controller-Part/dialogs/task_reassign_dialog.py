"""
机械臂不可用 → 任务重分配弹窗

当收到 /arm_unavailable_alert 时弹出，将不可用机械臂的任务分配给其他臂。
"""
from task_store import TASK_ERRORS, read_tasks, save_changes
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QComboBox, QMessageBox
)


class TaskReassignDialog(QDialog):
    """不可用机械臂 → 将其任务转移给其他臂"""

    def __init__(self, alert_data: dict, parent=None):
        super().__init__(parent)
        self._alert = alert_data
        self._status_ctrl = getattr(getattr(parent, "overview_page", None), "status_ctrl", None)
        self._unavailable_arm = alert_data.get("name", "unknown")
        self._unavailable_sn = alert_data.get("serial_no", "")
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        self.setWindowTitle(f"机械臂不可用 — {self._unavailable_arm}")
        self.setMinimumSize(560, 460)

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 20, 24, 20)

        # 告警提示
        msg = self._alert.get("message", f"机械臂 [{self._unavailable_arm}] 离线不可用。")
        hint = QLabel(f"⚠ {msg}\n请将其未完成的任务重新分配给其他机械臂。")
        hint.setWordWrap(True)
        hint.setStyleSheet(
            "color: #f38ba8; font-size: 13px; padding: 10px; "
            "background: #1e1e2e; border-radius: 6px; font-weight: 600;"
        )
        layout.addWidget(hint)

        # 设备信息
        info_group = QGroupBox("不可用设备")
        info_text = QLabel(
            f"名称: {self._unavailable_arm}\n"
            f"序列号: {self._unavailable_sn}\n"
            f"状态: {self._alert.get('status', 'unavailable')}"
        )
        info_text.setStyleSheet("font-size: 13px; padding: 4px;")
        info_v = QVBoxLayout(info_group)
        info_v.addWidget(info_text)
        layout.addWidget(info_group)

        # 当前任务
        task_group = QGroupBox("待重分配的任务")
        task_v = QVBoxLayout(task_group)
        self.task_table = QTableWidget(0, 4)
        self.task_table.setHorizontalHeaderLabels(
            ["任务ID", "动作", "目标物品", "目标位置"]
        )
        self.task_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.task_table.setMaximumHeight(160)
        task_v.addWidget(self.task_table)
        layout.addWidget(task_group)

        # 目标机械臂选择
        target_group = QGroupBox("目标机械臂")
        target_v = QVBoxLayout(target_group)
        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("将任务转移至:"))
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(180)
        target_row.addWidget(self.target_combo, 1)
        target_row.addStretch()
        target_v.addLayout(target_row)
        layout.addWidget(target_group)

        # 操作按钮
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)

        self.reassign_btn = QPushButton("📦 转移任务")
        self.reassign_btn.setObjectName("PrimaryBtn")
        self.reassign_btn.setMinimumHeight(40)
        self.reassign_btn.clicked.connect(self._on_reassign)
        btn_layout.addWidget(self.reassign_btn)

        self.skip_btn = QPushButton("跳过")
        self.skip_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.skip_btn)

        layout.addLayout(btn_layout)

    def _eligible(self, name):
        if name == self._unavailable_arm:
            return False
        if self._status_ctrl is None:
            return True
        states = self._status_ctrl.get_all_statuses()
        model = states.get(self._unavailable_arm, {}).get("types_of_robotic_arms")
        target = states.get(name, {})
        return (target.get("connection") == "AVAILABLE"
                and (not model or target.get("types_of_robotic_arms") == model))

    def _load_data(self):
        """加载不可用设备当前的任务，并填充目标下拉"""
        try:
            all_tasks = read_tasks()
        except TASK_ERRORS as exc:
            self.reassign_btn.setEnabled(False)
            self.target_combo.addItem(f"任务读取失败: {exc}")
            return
        self._all_tasks = all_tasks

        # 当前任务
        tasks = all_tasks.get(self._unavailable_arm, [])
        self.task_table.setRowCount(len(tasks))
        for i, task in enumerate(tasks):
            self.task_table.setItem(i, 0, QTableWidgetItem(str(task.get("task_id", i))))
            self.task_table.setItem(i, 1, QTableWidgetItem(str(task.get("action", "-"))))
            self.task_table.setItem(i, 2, QTableWidgetItem(
                str(task.get("target_item", task.get("description", "-")))))
            self.task_table.setItem(i, 3, QTableWidgetItem(str(task.get("target_place", "-"))))

        if not tasks:
            self.task_table.setRowCount(1)
            self.task_table.setItem(0, 0, QTableWidgetItem("(无任务)"))
            self.task_table.setSpan(0, 0, 1, 4)

        # 目标机械臂列表（排除不可用的和自己）
        target_arms = [a for a in all_tasks if self._eligible(a)]
        self.target_combo.clear()
        if target_arms:
            self.target_combo.addItems(sorted(target_arms))
            self.reassign_btn.setEnabled(bool(tasks))
        else:
            self.target_combo.addItem("(无可用机械臂)")
            self.reassign_btn.setEnabled(False)

    def _on_reassign(self):
        target = self.target_combo.currentText()
        if not target or target == "(无可用机械臂)":
            QMessageBox.warning(self, "错误", "请选择目标机械臂。")
            return

        tasks = self._all_tasks.get(self._unavailable_arm, [])
        if not tasks:
            QMessageBox.information(self, "提示",
                                    f"{self._unavailable_arm} 没有待处理的任务，无需转移。")
            self.accept()
            return

        ret = QMessageBox.question(
            self, "确认转移",
            f"将 {self._unavailable_arm} 的 {len(tasks)} 个任务\n"
            f"全部转移至 {target}？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
        )
        if ret != QMessageBox.Yes:
            return

        if not self._eligible(target):
            QMessageBox.warning(self, "目标不可用", "请重新选择在线且型号匹配的机械臂。")
            self._load_data()
            return

        # 同时清空源列表并追加目标列表，保留设备的注册信息。
        updates = {self._unavailable_arm: [], target: self._all_tasks[target] + tasks}
        if not save_changes(self, updates, self._all_tasks):
            return

        QMessageBox.information(
            self, "转移成功",
            f"已将 {self._unavailable_arm} 的 {len(tasks)} 个任务\n"
            f"全部转移至 {target}。\n请在「任务调度」页查看。"
        )
        self.accept()
