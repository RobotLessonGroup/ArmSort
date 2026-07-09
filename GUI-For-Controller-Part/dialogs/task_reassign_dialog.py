"""
机械臂不可用 → 任务重分配弹窗

当收到 /arm_unavailable_alert 时弹出，将不可用机械臂的任务分配给其他臂。
"""
import os
import yaml
import copy
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QComboBox, QMessageBox
)
from PyQt5.QtCore import Qt

TASK_YAML_PATH = os.path.expanduser("~/.smartarm/arm_tasks.yml")


def _load_all_task_arms() -> dict:
    """读取 arm_tasks.yml 中所有任务列表"""
    if not os.path.exists(TASK_YAML_PATH):
        return {}
    try:
        with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    tasks = {k: v for k, v in data.items() if isinstance(v, list)}
    # 确保所有任务都有 active 字段（兼容旧数据）
    for arm, task_list in tasks.items():
        for task in task_list:
            if isinstance(task, dict) and "active" not in task:
                task["active"] = True
    return tasks


def _save_tasks(tasks_data: dict):
    """保存任务数据，合并已有非任务配置"""
    existing = {}
    if os.path.exists(TASK_YAML_PATH):
        try:
            with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
                existing = yaml.safe_load(f) or {}
        except Exception:
            existing = {}
    if not isinstance(existing, dict):
        existing = {}

    # 覆盖任务键
    for arm_name, tasks in tasks_data.items():
        existing[arm_name] = tasks

    os.makedirs(os.path.dirname(TASK_YAML_PATH), exist_ok=True)
    with open(TASK_YAML_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(existing, f, default_flow_style=False,
                       allow_unicode=True, sort_keys=False)


class TaskReassignDialog(QDialog):
    """不可用机械臂 → 将其任务转移给其他臂"""

    def __init__(self, alert_data: dict, parent=None):
        super().__init__(parent)
        self._alert = alert_data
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

    def _load_data(self):
        """加载不可用设备当前的任务，并填充目标下拉"""
        all_tasks = _load_all_task_arms()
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
        target_arms = [a for a in all_tasks.keys()
                       if a != self._unavailable_arm]
        self.target_combo.clear()
        if target_arms:
            self.target_combo.addItems(sorted(target_arms))
            self.reassign_btn.setEnabled(True)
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

        # 执行转移
        all_tasks = copy.deepcopy(self._all_tasks)
        if target not in all_tasks:
            all_tasks[target] = []
        all_tasks[target].extend(all_tasks.pop(self._unavailable_arm, []))

        _save_tasks(all_tasks)

        QMessageBox.information(
            self, "转移成功",
            f"已将 {self._unavailable_arm} 的 {len(tasks)} 个任务\n"
            f"全部转移至 {target}。\n请在「任务调度」页查看。"
        )
        self.accept()
