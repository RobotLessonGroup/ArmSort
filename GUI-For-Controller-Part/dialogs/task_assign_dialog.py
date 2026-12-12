"""
新设备注册 + 直接分配任务弹窗
"""
import copy
from task_store import TASK_ERRORS, read_tasks, save_changes
from pages.task_page import TaskEditDialog, _reorder_task
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QFormLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox
)


class TaskAssignDialog(QDialog):
    """新设备发现 → 查看信息 + 直接分配任务"""

    def __init__(self, device_info: dict, parent=None):
        super().__init__(parent)
        self._device = device_info
        self._arm_name = device_info.get("name", device_info.get("serial_no", "unknown"))
        try:
            self._snapshot = read_tasks()
            self._tasks = copy.deepcopy(self._snapshot.get(self._arm_name, []))
        except TASK_ERRORS as exc:
            self._snapshot = None
            self._tasks = []
            self._error = str(exc)
        self.setWindowTitle(f"注册并分配任务 — {self._arm_name}")
        self.setMinimumSize(600, 560)
        self._build_ui()
        self._populate_info()
        self._refresh_table()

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
        self.task_table.setEditTriggers(QTableWidget.NoEditTriggers)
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
        dlg = TaskEditDialog(self)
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
        dlg = TaskEditDialog(self, task=self._tasks[row])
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
        if self._snapshot is None:
            QMessageBox.warning(self, "无法读取任务", self._error)
            return
        changes = {self._arm_name: [_reorder_task(t) for t in self._tasks]}
        if not save_changes(self, changes, self._snapshot):
            return
        QMessageBox.information(self, "注册成功", f"已注册 {self._arm_name} 并保存 {len(self._tasks)} 个任务。")
        self.accept()
