"""
机械臂任务调度页

读取 ~/.smartarm/arm_tasks.yml，支持对任务列表的增删改查。
参考 MainPart controller_interfaces/arm_tsak_info.py 的任务格式。
"""
import os
import yaml
import copy
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QGroupBox,
    QComboBox, QMessageBox, QTextEdit, QSplitter, QFrame,
    QDialog, QFormLayout, QDialogButtonBox, QSpinBox
)
from PyQt5.QtCore import Qt, QTimer


# 参考 MainPart arm_tsak_info.py: DEFAULT_DIR / DEFAULT_FILE_NAME
TASK_YAML_PATH = os.path.expanduser("~/.smartarm/arm_tasks.yml")

# 任务字段（参考 MainPart planning_coordinator_node.py 中的 task 结构）
# typ: str → QLineEdit, int → QSpinBox, "label" → QComboBox (从 YOLO labels 选择)
TASK_FIELDS = [
    ("task_id",       "任务ID",       str,     ""),
    ("action",        "动作",         str,     "pick"),
    ("target_item",   "目标物品",     str,     ""),
    ("target_class_id","目标类别",     "label", 0),
    ("target_place",  "目标仓库位置",  int,     5),
    ("speed",         "速度",         int,     40),
    ("description",   "描述",         str,     ""),
]


class TaskEditDialog(QDialog):
    """任务新增 / 编辑弹窗"""

    def __init__(self, parent=None, task: dict = None):
        super().__init__(parent)
        self.setWindowTitle("编辑任务" if task else "新增任务")
        self.setMinimumWidth(420)
        self._task = task
        self._widgets = {}
        self._build_ui()
        if task:
            self._load_task(task)

    def _build_ui(self):
        from interfaces.YOLO.labels import get_labels, get_label_source

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 16, 20, 16)

        form = QFormLayout()
        form.setSpacing(10)

        self._label_names = get_labels()
        label_source = get_label_source()

        for key, label, typ, default in TASK_FIELDS:
            if typ == "label":
                w = QComboBox()
                w.setMinimumWidth(200)
                for i, name in enumerate(self._label_names):
                    w.addItem(f"[{i}] {name}", i)
                w.setCurrentIndex(default if isinstance(default, int) else 0)
            elif typ == int:
                w = QSpinBox()
                w.setRange(0, 9999)
                w.setValue(default)
            else:
                w = QLineEdit()
                w.setPlaceholderText(str(default) if default else label)
                if default and typ == str:
                    w.setText(str(default))
            self._widgets[key] = w
            form.addRow(f"{label}:", w)

        # 标签来源提示
        src_hint = QLabel(f"标签来源: {label_source} ({len(self._label_names)} 类)")
        src_hint.setStyleSheet("color: #6c7086; font-size: 11px; padding: 0 4px;")
        form.addRow("", src_hint)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load_task(self, task: dict):
        for key, label, typ, _ in TASK_FIELDS:
            val = task.get(key, task.get(label, ""))
            if val is None:
                val = "" if typ == str else 0
            w = self._widgets[key]
            if typ == "label":
                try:
                    class_id = int(val)
                    if 0 <= class_id < len(self._label_names):
                        w.setCurrentIndex(class_id)
                except (ValueError, TypeError):
                    # val 可能是字符串标签名
                    from interfaces.YOLO.labels import class_id_from_label
                    cid = class_id_from_label(str(val))
                    if cid >= 0:
                        w.setCurrentIndex(cid)
            elif typ == int:
                try:
                    w.setValue(int(val))
                except (ValueError, TypeError):
                    w.setValue(0)
            else:
                w.setText(str(val))

    def get_task(self) -> dict:
        task = {}
        for key, label, typ, _ in TASK_FIELDS:
            w = self._widgets[key]
            if typ == "label":
                task[key] = w.currentData()  # class_id int
            elif typ == int:
                task[key] = w.value()
            else:
                task[key] = w.text().strip()
        return task


class TaskPage(QWidget):
    """机械臂任务调度：读取 YAML 任务配置，支持增删改查"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_tasks: dict = {}       # {arm_name: [task_dict, ...]}
        self._current_arm: str = ""
        self._build_ui()
        QTimer.singleShot(500, self.refresh)

    # ================================================================
    # UI
    # ================================================================
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题
        title = QLabel("机械臂任务调度")
        title.setObjectName("PageHeader")
        layout.addWidget(title)

        desc_layout = QHBoxLayout()
        desc_layout.setContentsMargins(24, 4, 24, 4)
        desc = QLabel(f"任务配置文件 · {TASK_YAML_PATH}")
        desc.setObjectName("PageDesc")
        desc_layout.addWidget(desc)
        desc_layout.addStretch()

        self.file_status = QLabel("")
        desc_layout.addWidget(self.file_status)
        layout.addLayout(desc_layout)

        # ---- 工具栏 ----
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(24, 8, 24, 8)

        toolbar.addWidget(QLabel("选择机械臂:"))
        self.arm_combo = QComboBox()
        self.arm_combo.setMinimumWidth(160)
        self.arm_combo.currentTextChanged.connect(self._on_arm_changed)
        toolbar.addWidget(self.arm_combo)

        toolbar.addSpacing(12)

        self.add_btn = QPushButton("➕ 新增任务")
        self.add_btn.setObjectName("PrimaryBtn")
        self.add_btn.clicked.connect(self._add_task)
        toolbar.addWidget(self.add_btn)

        self.edit_btn = QPushButton("✏ 编辑")
        self.edit_btn.clicked.connect(self._edit_task)
        self.edit_btn.setEnabled(False)
        toolbar.addWidget(self.edit_btn)

        self.delete_btn = QPushButton("🗑 删除")
        self.delete_btn.setObjectName("DangerBtn")
        self.delete_btn.clicked.connect(self._delete_task)
        self.delete_btn.setEnabled(False)
        toolbar.addWidget(self.delete_btn)

        toolbar.addStretch()

        self.refresh_btn = QPushButton("刷新任务")
        self.refresh_btn.setObjectName("PrimaryBtn")
        self.refresh_btn.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_btn)

        layout.addLayout(toolbar)

        # ---- 主体：左右分栏 ----
        splitter = QSplitter(Qt.Horizontal)

        # 左侧：任务列表表格
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)

        table_label = QLabel("任务列表")
        table_label.setStyleSheet(
            "color: #00d9ff; font-weight: 600; padding: 4px 0;"
        )
        left_layout.addWidget(table_label)

        self.task_table = QTableWidget(0, 5)
        self.task_table.setHorizontalHeaderLabels(
            ["任务ID", "动作", "目标物品", "类别ID", "目标位置"]
        )
        self.task_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.task_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.task_table.setAlternatingRowColors(True)
        self.task_table.itemSelectionChanged.connect(self._on_task_selected)
        self.task_table.doubleClicked.connect(lambda _: self._edit_task())
        left_layout.addWidget(self.task_table, 1)

        splitter.addWidget(left)

        # 右侧：任务详情 + 统计
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 0, 0, 0)

        detail_group = QGroupBox("任务详情")
        detail_v = QVBoxLayout(detail_group)
        self.detail_text = QTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 12px;"
        )
        detail_v.addWidget(self.detail_text)
        right_layout.addWidget(detail_group)

        stats_group = QGroupBox("统计概览")
        stats_v = QVBoxLayout(stats_group)
        self.stats_label = QLabel("")
        self.stats_label.setWordWrap(True)
        self.stats_label.setStyleSheet("font-size: 13px; padding: 4px;")
        stats_v.addWidget(self.stats_label)
        right_layout.addWidget(stats_group)

        right_layout.addStretch()
        splitter.addWidget(right)

        splitter.setSizes([500, 300])
        layout.addWidget(splitter, 1)

        # 空态
        self.empty_label = QLabel(
            "未读取到任务配置\n请确认 ~/.smartarm/arm_tasks.yml 存在且格式正确"
        )
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet(
            "color: #6c7086; font-size: 14px; padding: 40px;"
        )
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

    # ================================================================
    # 数据加载 & 保存
    # ================================================================
    def refresh(self):
        """
        读取 arm_tasks.yml，刷新任务列表。
        参考 MainPart arm_tsak_info.py: load_all_tasks()
        """
        if not os.path.exists(TASK_YAML_PATH):
            self.file_status.setText("⚠ 配置文件不存在")
            self.file_status.setStyleSheet("color: #f38ba8;")
            self._all_tasks = {}
            self._populate_all()
            return

        try:
            with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        except Exception as e:
            self.file_status.setText(f"⚠ 解析失败: {e}")
            self.file_status.setStyleSheet("color: #f38ba8;")
            self._all_tasks = {}
            self._populate_all()
            return

        # 过滤：只取值是 list 的键（任务列表），排除 arm 配置块
        tasks_by_arm = {}
        for key, val in data.items():
            if isinstance(val, list):
                tasks_by_arm[key] = val

        self._all_tasks = tasks_by_arm

        total_tasks = sum(len(v) for v in tasks_by_arm.values())
        arm_count = len(tasks_by_arm)
        from datetime import datetime
        ts = datetime.fromtimestamp(os.path.getmtime(TASK_YAML_PATH)).strftime("%H:%M:%S")
        self.file_status.setText(f"● {arm_count} 台 · {total_tasks} 个任务 · {ts}")
        self.file_status.setStyleSheet("color: #a6e3a1;")

        self._populate_all()

    def _save_to_yaml(self):
        """
        将 self._all_tasks 写回 YAML 文件。
        合并已有的非任务配置（如 arm 定义），只覆盖任务列表部分。
        """
        # 先读取现有文件，保留非任务配置
        existing = {}
        if os.path.exists(TASK_YAML_PATH):
            try:
                with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
                    existing = yaml.safe_load(f) or {}
            except Exception:
                existing = {}
        if not isinstance(existing, dict):
            existing = {}

        # 覆盖任务列表键
        for arm_name, tasks in self._all_tasks.items():
            existing[arm_name] = tasks

        # 确保目录存在
        os.makedirs(os.path.dirname(TASK_YAML_PATH), exist_ok=True)

        with open(TASK_YAML_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(existing, f, default_flow_style=False,
                           allow_unicode=True, sort_keys=False)

    def _populate_all(self):
        """填充 arm_combo + task_table + stats"""
        current = self.arm_combo.currentText()
        self.arm_combo.blockSignals(True)
        self.arm_combo.clear()
        arm_names = sorted(self._all_tasks.keys())
        if arm_names:
            self.arm_combo.addItems(arm_names)
            if current in arm_names:
                self.arm_combo.setCurrentText(current)
        else:
            self.arm_combo.addItem("(无任务)")
        self.arm_combo.blockSignals(False)

        has_data = len(self._all_tasks) > 0
        self.task_table.setVisible(has_data)
        self.empty_label.setVisible(not has_data)

        if has_data:
            self._current_arm = self.arm_combo.currentText()
            self._populate_task_table()
        else:
            self.task_table.setRowCount(0)
            self.detail_text.clear()
            self.stats_label.setText("")
            self._set_crud_enabled(False)

    def _populate_task_table(self):
        from interfaces.YOLO.labels import get_label

        arm = self._current_arm
        tasks = self._all_tasks.get(arm, [])

        # 更新表头
        self.task_table.setHorizontalHeaderLabels(
            ["任务ID", "动作", "目标物品", "目标类别", "目标位置"]
        )

        self.task_table.setRowCount(len(tasks))
        for i, task in enumerate(tasks):
            tid = str(task.get("task_id", i))
            action = str(task.get("action", "-"))
            target = str(task.get("target_item", task.get("description", "-")))
            try:
                cid = int(task.get("target_class_id", -1))
            except (ValueError, TypeError):
                cid = -1
            class_display = f"[{cid}] {get_label(cid)}" if cid >= 0 else str(task.get("target_class_id", "-"))
            place = str(task.get("target_place", "-"))

            self.task_table.setItem(i, 0, QTableWidgetItem(tid))
            self.task_table.setItem(i, 1, QTableWidgetItem(action))
            self.task_table.setItem(i, 2, QTableWidgetItem(target))
            self.task_table.setItem(i, 3, QTableWidgetItem(class_display))
            self.task_table.setItem(i, 4, QTableWidgetItem(place))

        # 统计
        total = len(tasks)
        actions = set(str(t.get("action", "")) for t in tasks)
        classes = set(str(t.get("target_class_id", "")) for t in tasks)
        self.stats_label.setText(
            f"任务总数: {total}\n"
            f"动作类型: {', '.join(a for a in actions if a) or '-'}\n"
            f"目标类别: {', '.join(c for c in classes if c) or '-'}"
        )

    # ================================================================
    # 交互
    # ================================================================
    def _on_arm_changed(self, name: str):
        if name == "(无任务)" or not name:
            return
        self._current_arm = name
        self._populate_task_table()
        self.detail_text.clear()

    def _on_task_selected(self):
        """选中某行时展示详情并启用编辑/删除按钮"""
        arm = self._current_arm
        tasks = self._all_tasks.get(arm, [])
        rows = self.task_table.selectionModel().selectedRows()

        if not rows or not tasks:
            self.detail_text.clear()
            self._set_crud_enabled(False)
            return

        row = rows[0].row()
        if row >= len(tasks):
            self.detail_text.clear()
            self._set_crud_enabled(False)
            return

        task = tasks[row]
        import json
        self.detail_text.setPlainText(
            json.dumps(task, indent=2, ensure_ascii=False)
        )
        self._set_crud_enabled(True)

    def _set_crud_enabled(self, enabled: bool):
        self.edit_btn.setEnabled(enabled)
        self.delete_btn.setEnabled(enabled)

    def _selected_row(self) -> int:
        rows = self.task_table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    # ---- 新增 ----
    def _add_task(self):
        arm = self._current_arm
        if not arm or arm == "(无任务)":
            QMessageBox.warning(self, "提示", "请先选择一个机械臂。")
            return

        current_count = len(self._all_tasks.get(arm, []))
        if current_count >= 4:
            QMessageBox.warning(
                self, "超出限制",
                f"机械臂 {arm} 已有 {current_count} 个任务（上限 4 个）。\n"
                "请先删除不需要的任务后再添加。"
            )
            return

        dlg = TaskEditDialog(self)
        if dlg.exec_() != QDialog.Accepted:
            return

        new_task = dlg.get_task()
        if not new_task.get("task_id"):
            QMessageBox.warning(self, "提示", "任务ID 不能为空。")
            return

        if arm not in self._all_tasks:
            self._all_tasks[arm] = []
        self._all_tasks[arm].append(new_task)

        self._save_to_yaml()
        self.refresh()

    # ---- 编辑 ----
    def _edit_task(self):
        arm = self._current_arm
        row = self._selected_row()
        if row < 0 or not arm:
            return

        tasks = self._all_tasks.get(arm, [])
        if row >= len(tasks):
            return

        old_task = tasks[row]
        dlg = TaskEditDialog(self, task=old_task)
        if dlg.exec_() != QDialog.Accepted:
            return

        updated = dlg.get_task()
        if not updated.get("task_id"):
            QMessageBox.warning(self, "提示", "任务ID 不能为空。")
            return

        tasks[row] = updated
        self._save_to_yaml()
        self.refresh()

    # ---- 删除 ----
    def _delete_task(self):
        arm = self._current_arm
        row = self._selected_row()
        if row < 0 or not arm:
            return

        tasks = self._all_tasks.get(arm, [])
        if row >= len(tasks):
            return

        task = tasks[row]
        tid = task.get("task_id", f"#{row}")

        ret = QMessageBox.question(
            self, "确认删除",
            f"确定要删除任务 [{tid}] 吗？\n此操作不可撤销。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if ret != QMessageBox.Yes:
            return

        del tasks[row]
        if not tasks:
            del self._all_tasks[arm]

        self._save_to_yaml()
        self.refresh()

    # ================================================================
    # 外部接口
    # ================================================================
    def set_arm_list(self, arm_list: list):
        self.refresh()

    def close(self):
        pass
