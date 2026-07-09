"""
新设备注册 + 直接分配任务弹窗
"""
import os
import yaml
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QFormLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QLineEdit, QSpinBox, QComboBox
)
from PyQt5.QtCore import Qt

TASK_YAML_PATH = os.path.expanduser("~/.smartarm/arm_tasks.yml")

TASK_FIELDS = [
    ("task_id", "任务ID"), ("action", "动作"), ("target_item", "目标物品"),
    ("target_class_id", "目标类别"), ("target_place", "目标位置"),
    ("speed", "速度"), ("description", "描述"),
]


class TaskAssignDialog(QDialog):
    """新设备发现 → 查看信息 + 直接分配任务"""

    def __init__(self, device_info: dict, parent=None):
        super().__init__(parent)
        self._device = device_info
        self._arm_name = device_info.get("name", device_info.get("serial_no", "unknown"))
        self._tasks = []
        self.setWindowTitle(f"注册并分配任务 — {self._arm_name}")
        self.setMinimumSize(600, 560)
        self._build_ui()
        self._populate_info()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(24, 20, 24, 20)

        hint = QLabel(f"发现未配置设备「{self._arm_name}」，请确认信息并分配任务。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #d46b08; font-size: 13px; padding: 8px; background: #fff7e6; border-radius: 8px;")
        layout.addWidget(hint)

        # 设备信息
        info_group = QGroupBox("设备信息")
        self.info_form = QFormLayout(info_group)
        self.info_form.setSpacing(8)
        layout.addWidget(info_group)

        # 任务列表
        task_group = QGroupBox("任务分配")
        tv = QVBoxLayout(task_group)
        self.task_table = QTableWidget(0, 4)
        self.task_table.setHorizontalHeaderLabels(["任务ID", "动作", "目标物品", "目标位置"])
        self.task_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setMaximumHeight(160)
        tv.addWidget(self.task_table)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        add_btn = QPushButton("➕ 添加任务")
        add_btn.setStyleSheet("background: #1890ff; color: #fff; border: none; border-radius: 6px; padding: 6px 14px; font-size: 12px; font-weight: 600;")
        add_btn.clicked.connect(self._add_task)
        btn_row.addWidget(add_btn)
        edit_btn = QPushButton("✏ 编辑")
        edit_btn.clicked.connect(self._edit_task)
        btn_row.addWidget(edit_btn)
        del_btn = QPushButton("🗑 删除")
        del_btn.setStyleSheet("background: #fff1f0; color: #f5222d; border: 1px solid #ffa39e; border-radius: 6px; padding: 6px 14px; font-size: 12px;")
        del_btn.clicked.connect(self._delete_task)
        btn_row.addWidget(del_btn)
        btn_row.addStretch()
        tv.addLayout(btn_row)
        layout.addWidget(task_group)

        # 底部
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        cancel = QPushButton("取消")
        cancel.setStyleSheet("background: transparent; color: #8c8c8c; border: 1px solid #e8e8e8; border-radius: 8px; padding: 10px 20px;")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        bottom.addStretch()
        confirm = QPushButton("✔ 注册并保存任务")
        confirm.setStyleSheet("background: #1890ff; color: #fff; border: none; border-radius: 8px; padding: 10px 20px; font-weight: 600;")
        confirm.clicked.connect(self._on_confirm)
        bottom.addWidget(confirm)
        layout.addLayout(bottom)

    def _populate_info(self):
        for label, key in [("名称", "name"), ("序列号", "serial_no"),
                           ("型号", "types_of_robotic_arms"), ("IP", "ip"), ("端口", "port")]:
            val = self._device.get(key, "-") or "-"
            self.info_form.addRow(f"{label}:", QLabel(str(val)))

    def _refresh_table(self):
        self.task_table.setRowCount(len(self._tasks))
        for i, t in enumerate(self._tasks):
            self.task_table.setItem(i, 0, QTableWidgetItem(str(t.get("task_id", ""))))
            self.task_table.setItem(i, 1, QTableWidgetItem(str(t.get("action", ""))))
            self.task_table.setItem(i, 2, QTableWidgetItem(str(t.get("target_item", ""))))
            self.task_table.setItem(i, 3, QTableWidgetItem(str(t.get("target_place", ""))))

    def _add_task(self):
        from interfaces.YOLO.labels import get_labels
        dlg = _TaskEditInline(list(get_labels()), parent=self)
        if dlg.exec_() != QDialog.Accepted:
            return
        task = dlg.get_task()
        if not task.get("task_id"):
            QMessageBox.warning(self, "提示", "任务ID不能为空")
            return
        self._tasks.append(task)
        self._refresh_table()

    def _edit_task(self):
        row = self.task_table.currentRow()
        if row < 0 or row >= len(self._tasks):
            return
        from interfaces.YOLO.labels import get_labels
        dlg = _TaskEditInline(list(get_labels()), task=self._tasks[row], parent=self)
        if dlg.exec_() != QDialog.Accepted:
            return
        task = dlg.get_task()
        if not task.get("task_id"):
            return
        self._tasks[row] = task
        self._refresh_table()

    def _delete_task(self):
        row = self.task_table.currentRow()
        if row < 0 or row >= len(self._tasks):
            return
        del self._tasks[row]
        self._refresh_table()

    def _on_confirm(self):
        existing = {}
        if os.path.exists(TASK_YAML_PATH):
            try:
                with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
                    existing = yaml.safe_load(f) or {}
            except Exception:
                pass
        if not isinstance(existing, dict):
            existing = {}

        from pages.task_page import _reorder_task
        # 确保新任务有 active 字段
        for t in self._tasks:
            if "active" not in t:
                t["active"] = True
        existing[self._arm_name] = [_reorder_task(t) for t in self._tasks]

        os.makedirs(os.path.dirname(TASK_YAML_PATH), exist_ok=True)
        with open(TASK_YAML_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(existing, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

        QMessageBox.information(self, "注册成功", f"已注册 {self._arm_name} 并保存 {len(self._tasks)} 个任务。")
        self.accept()


class _TaskEditInline(QDialog):
    """内联任务编辑弹窗"""

    def __init__(self, label_names: list, task: dict = None, parent=None):
        super().__init__(parent)
        self._label_names = label_names
        self.setWindowTitle("编辑任务" if task else "新增任务")
        self.setMinimumWidth(400)
        self._widgets = {}
        self._build_ui()
        if task:
            self._load(task)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 16, 20, 16)
        form = QFormLayout()
        form.setSpacing(8)
        for key, label in TASK_FIELDS:
            if key == "target_class_id":
                w = QComboBox()
                for i, name in enumerate(self._label_names):
                    w.addItem(f"[{i}] {name}", i)
            elif key in ("target_place", "speed"):
                w = QSpinBox()
                w.setRange(0, 9999)
            else:
                w = QLineEdit()
            self._widgets[key] = w
            form.addRow(f"{label}:", w)
        layout.addLayout(form)
        from PyQt5.QtWidgets import QDialogButtonBox
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _load(self, task: dict):
        for key, _ in TASK_FIELDS:
            val = task.get(key, "")
            w = self._widgets[key]
            if key == "target_class_id":
                try:
                    cid = int(val)
                    if 0 <= cid < len(self._label_names):
                        w.setCurrentIndex(cid)
                except (ValueError, TypeError):
                    pass
            elif key in ("target_place", "speed"):
                try:
                    w.setValue(int(val))
                except (ValueError, TypeError):
                    pass
            else:
                w.setText(str(val) if val else "")

    def get_task(self) -> dict:
        task = {}
        for key, _ in TASK_FIELDS:
            w = self._widgets[key]
            if key == "target_class_id":
                task[key] = w.currentData()
            elif key in ("target_place", "speed"):
                task[key] = w.value()
            else:
                task[key] = w.text().strip()
        return task
