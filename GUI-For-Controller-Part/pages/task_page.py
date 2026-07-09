"""
机械臂任务调度页 — 现代卡片式
读取 ~/.smartarm/arm_tasks.yml，支持增删改查
"""
import os, yaml, copy
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QGroupBox,
    QComboBox, QMessageBox, QSplitter, QFrame,
    QDialog, QFormLayout, QDialogButtonBox, QSpinBox, QCheckBox
)
# QSplitter already imported
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QColor, QBrush

TASK_YAML_PATH = os.path.expanduser("~/.smartarm/arm_tasks.yml")

# 任务字段写入顺序（与 YAML 展示一致）
TASK_KEY_ORDER = ["action", "description", "speed", "target_class_id",
                  "target_item", "target_place", "task_id", "active"]


def _reorder_task(task: dict) -> dict:
    """按 TASK_KEY_ORDER 重排任务字典键顺序，并确保 active 字段存在"""
    ordered = {}
    for key in TASK_KEY_ORDER:
        if key in task:
            ordered[key] = task[key]
    for key in task:
        if key not in ordered:
            ordered[key] = task[key]
    if "active" not in ordered:
        ordered["active"] = True
    return ordered

TASK_FIELDS = [
    ("task_id", "任务ID", str, ""),
    ("action", "动作", str, "pick"),
    ("target_item", "目标物品", str, ""),
    ("target_class_id", "目标类别", "label", 0),
    ("target_place", "目标仓库位置", "place", 5),
    ("speed", "速度", int, 40),
    ("description", "描述", str, ""),
    ("active", "活跃", bool, True),
]

TABLE_STYLE = """
    QTableWidget { background: transparent; border: none; gridline-color: #f5f5f5; font-size: 13px; }
    QTableWidget::item { padding: 8px 10px; border-bottom: 1px solid #fafafa; }
    QHeaderView::section { background: #fafafa; color: #8c8c8c; border: none; border-bottom: 1px solid #f0f0f0; padding: 10px 10px; font-size: 12px; font-weight: 600; }
"""
CARD_STYLE = """
    QFrame#TaskCard { background: #ffffff; border: 1px solid #f0f0f0; border-radius: 12px; }
"""


class TaskEditDialog(QDialog):
    """任务新增 / 编辑弹窗"""

    def __init__(self, parent=None, task: dict = None):
        super().__init__(parent)
        self.setWindowTitle("编辑任务" if task else "新增任务")
        self.setMinimumWidth(420)
        self._task = task
        self._is_new = task is None
        self._widgets = {}
        # 新任务自动生成 task_id
        if task is None:
            from datetime import datetime
            auto_id = f"task_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            task = {"task_id": auto_id, "action": "pick", "speed": 40, "active": True}
        self._build_ui()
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
                w = QComboBox(); w.setMinimumWidth(200)
                for i, name in enumerate(self._label_names):
                    w.addItem(f"[{i}] {name}", i)
                w.setCurrentIndex(default if isinstance(default, int) else 0)
            elif typ == "place":
                w = QComboBox(); w.setMinimumWidth(120)
                for p in [5, 6, 7, 8]:
                    w.addItem(f"仓库槽位 {p}", p)
                w.setCurrentIndex(0)
            elif typ == int:
                w = QSpinBox(); w.setRange(0, 9999); w.setValue(default)
            elif typ == bool:
                w = QComboBox(); w.setMinimumWidth(100)
                w.addItem("是", True)
                w.addItem("否", False)
                w.setCurrentIndex(0 if default else 1)
            else:
                w = QLineEdit(); w.setPlaceholderText(str(default) if default else label)
                if default and typ == str:
                    w.setText(str(default))
            self._widgets[key] = w
            row_label = f"{label}:"
            if key == "task_id":
                w.setReadOnly(True)
                w.setStyleSheet("QLineEdit { background: #f5f5f5; color: #8c8c8c; border: 1px solid #e8e8e8; border-radius: 6px; padding: 6px 10px; }")
                row_label = f"{label} (自动):"
            form.addRow(row_label, w)
        src_hint = QLabel(f"标签来源: {label_source} ({len(self._label_names)} 类)")
        src_hint.setStyleSheet("color: #8c8c8c; font-size: 11px;")
        form.addRow("", src_hint)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load_task(self, task: dict):
        for key, label, typ, _ in TASK_FIELDS:
            val = task.get(key)
            if val is None:
                val = "" if typ == str else (0 if typ == int else False)
            w = self._widgets.get(key)
            if w is None:
                continue
            if typ == "label":
                try:
                    cid = int(val) if val != "" else 0
                    if 0 <= cid < len(self._label_names):
                        w.setCurrentIndex(cid)
                except (ValueError, TypeError):
                    from interfaces.YOLO.labels import class_id_from_label
                    cid = class_id_from_label(str(val))
                    if cid >= 0:
                        w.setCurrentIndex(cid)
            elif typ == "place":
                try:
                    p = int(val)
                    idx = w.findData(p)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                except (ValueError, TypeError):
                    pass
            elif typ == int:
                try:
                    w.setValue(int(val))
                except (ValueError, TypeError):
                    w.setValue(0)
            elif typ == bool:
                if isinstance(val, bool):
                    w.setCurrentIndex(0 if val else 1)
                elif isinstance(val, str):
                    w.setCurrentIndex(0 if val.lower() in ("true", "yes", "是", "1") else 1)
                else:
                    w.setCurrentIndex(0 if val else 1)
            else:
                w.setText(str(val) if val else "")

    def get_task(self) -> dict:
        # 从原始任务复制，保留运行时字段（如 position）
        task = dict(self._task) if self._task else {}
        for key, label, typ, _ in TASK_FIELDS:
            w = self._widgets.get(key)
            if w is None:
                continue
            if typ == "label":
                task[key] = w.currentData()
            elif typ == "place":
                task[key] = w.currentData()
            elif typ == int:
                task[key] = w.value()
            elif typ == bool:
                task[key] = w.currentData()
            else:
                task[key] = w.text().strip()
        return task


class TaskPage(QWidget):
    """机械臂任务调度"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_tasks: dict = {}
        self._task_keys: set = set()
        self._current_arm: str = ""
        self._build_ui()
        QTimer.singleShot(500, self.refresh)

    # ══════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════
    def _build_ui(self):
        self.setStyleSheet("background: #f5f6f9;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # 标题
        title = QLabel("机械臂任务调度")
        title.setFont(self._f(22, 700))
        title.setStyleSheet("color: #262626; background: transparent;")
        layout.addWidget(title)

        desc_row = QHBoxLayout()
        desc = QLabel(f"任务配置文件 · {TASK_YAML_PATH}")
        desc.setFont(self._f(13, 400))
        desc.setStyleSheet("color: #8c8c8c; background: transparent;")
        desc_row.addWidget(desc)
        desc_row.addStretch()
        self.file_status = QLabel("")
        self.file_status.setFont(self._f(12))
        desc_row.addWidget(self.file_status)
        layout.addLayout(desc_row)

        # 工具栏
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("选择机械臂:"))
        toolbar.itemAt(0).widget().setStyleSheet("color: #8c8c8c; font-size: 13px; background: transparent;")
        self.arm_combo = QComboBox()
        self.arm_combo.setMinimumWidth(160)
        self.arm_combo.setStyleSheet("""
            QComboBox { background: #ffffff; border: 1px solid #e8e8e8; border-radius: 8px; padding: 6px 10px; font-size: 13px; color: #262626; }
            QComboBox:focus { border-color: #1890ff; }
            QComboBox::drop-down { border: none; width: 20px; }
            QComboBox QAbstractItemView { background: #ffffff; border: 1px solid #e8e8e8; border-radius: 6px; }
        """)
        self.arm_combo.currentTextChanged.connect(self._on_arm_changed)
        toolbar.addWidget(self.arm_combo)
        toolbar.addSpacing(12)

        for text, slot, primary in [("➕ 新增任务", self._add_task, True), ("✏ 编辑", self._edit_task, False), ("🗑 删除", self._delete_task, False), ("🔄 切换活跃", self._toggle_active, False)]:
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            if text == "🗑 删除":
                btn.setStyleSheet("""
                    QPushButton { background: #fff1f0; color: #f5222d; border: 1px solid #ffa39e; border-radius: 8px; padding: 8px 16px; font-size: 12px; font-weight: 600; }
                    QPushButton:hover { background: #fff2f0; }
                """)
            elif primary:
                btn.setStyleSheet("""
                    QPushButton { background: #1890ff; color: #ffffff; border: none; border-radius: 8px; padding: 8px 16px; font-size: 12px; font-weight: 600; }
                    QPushButton:hover { background: #40a9ff; }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton { background: #fafafa; color: #262626; border: 1px solid #e8e8e8; border-radius: 8px; padding: 8px 16px; font-size: 12px; }
                    QPushButton:hover { border-color: #1890ff; color: #1890ff; }
                """)
            if text == "✏ 编辑":
                self.edit_btn = btn
                btn.setEnabled(False)
            elif text == "🗑 删除":
                self.delete_btn = btn
                btn.setEnabled(False)
            elif text == "🔄 切换活跃":
                self.toggle_active_btn = btn
                btn.setEnabled(False)
            toolbar.addWidget(btn)

        toolbar.addStretch()
        self.refresh_btn = QPushButton("刷新任务")
        self.refresh_btn.setStyleSheet("""
            QPushButton { background: #1890ff; color: #ffffff; border: none; border-radius: 8px; padding: 8px 16px; font-size: 12px; font-weight: 600; }
            QPushButton:hover { background: #40a9ff; }
        """)
        self.refresh_btn.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_btn)
        layout.addLayout(toolbar)

        # 主体
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)
        splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")
        splitter.setContentsMargins(0, 0, 0, 0)

        left_card, lcl = self._make_card("任务列表")
        self.task_table = QTableWidget(0, 6)
        self.task_table.setHorizontalHeaderLabels(["任务ID", "动作", "目标物品", "目标类别", "目标位置", "活跃"])
        self.task_table.setStyleSheet(TABLE_STYLE)
        self.task_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.task_table.setShowGrid(False)
        self.task_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.task_table.itemSelectionChanged.connect(self._on_task_selected)
        self.task_table.doubleClicked.connect(lambda _: self._edit_task())
        lcl.addWidget(self.task_table, 1)
        splitter.addWidget(left_card)

        # 右侧：任务详情 + 统计概览（垂直可拖拽）
        v_splitter = QSplitter(Qt.Vertical)
        v_splitter.setHandleWidth(6)
        v_splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")

        detail_card, dcl = self._make_card("任务详情")
        self.detail_widget = QWidget()
        self.detail_widget.setStyleSheet("background: transparent;")
        self.detail_form = QFormLayout(self.detail_widget)
        self.detail_form.setSpacing(10)
        self.detail_form.setContentsMargins(4, 4, 4, 4)
        self._detail_labels = {}
        for key, label in [("task_id", "任务ID"), ("action", "动作"), ("target_item", "目标物品"),
                           ("target_class_id", "目标类别"), ("target_place", "目标位置"),
                           ("speed", "速度"), ("description", "描述"), ("active", "活跃")]:
            val = QLabel("—")
            val.setFont(self._f(12))
            val.setStyleSheet("color: #334155; background: transparent;")
            val.setWordWrap(True)
            self._detail_labels[key] = val
            self.detail_form.addRow(self._make_detail_label(label), val)
        dcl.addWidget(self.detail_widget, 1)
        v_splitter.addWidget(detail_card)

        stats_card, scl = self._make_card("统计概览")
        self.stats_label = QLabel("")
        self.stats_label.setWordWrap(True)
        self.stats_label.setFont(self._f(13))
        self.stats_label.setStyleSheet("color: #334155; padding: 4px; background: transparent;")
        scl.addWidget(self.stats_label, 1)
        v_splitter.addWidget(stats_card)
        v_splitter.setSizes([250, 150])

        splitter.addWidget(v_splitter)
        splitter.setSizes([500, 300])
        layout.addWidget(splitter, 1)

    def _make_card(self, title_text: str) -> tuple:
        card = QFrame()
        card.setObjectName("TaskCard")
        card.setStyleSheet(CARD_STYLE)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)
        tl = QLabel(title_text)
        tl.setFont(self._f(14, 600))
        tl.setStyleSheet("color: #262626; background: transparent; border: none;")
        cl.addWidget(tl)
        sep = QFrame(); sep.setFrameShape(QFrame.HLine); sep.setStyleSheet("background: #f0f0f0; max-height: 1px; border: none;")
        cl.addWidget(sep)
        return card, cl

    # ══════════════════════════════════════════════════════════
    # 数据加载 & 保存
    # ══════════════════════════════════════════════════════════
    def refresh(self):
        if not os.path.exists(TASK_YAML_PATH):
            self.file_status.setText("⚠ 配置文件不存在")
            self.file_status.setStyleSheet("color: #fa8c16;")
            self._all_tasks = {}
            self._populate_all()
            return
        try:
            with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        except Exception as e:
            self.file_status.setText(f"⚠ 解析失败: {e}")
            self.file_status.setStyleSheet("color: #f5222d;")
            self._all_tasks = {}
            self._populate_all()
            return

        tasks_by_arm = {}
        task_keys = set()
        for key, val in data.items():
            if isinstance(val, list) and all(isinstance(item, dict) for item in val):
                tasks_by_arm[key] = val
                task_keys.add(key)
        self._all_tasks = tasks_by_arm
        self._task_keys = task_keys

        total_tasks = sum(len(v) for v in tasks_by_arm.values())
        total_active = sum(sum(1 for t in v if t.get("active", True)) for v in tasks_by_arm.values())
        arm_count = len(tasks_by_arm)
        from datetime import datetime
        ts = datetime.fromtimestamp(os.path.getmtime(TASK_YAML_PATH)).strftime("%H:%M:%S")
        self.file_status.setText(f"● {arm_count} 台 · {total_tasks} 个任务（{total_active} 活跃）· {ts}")
        self.file_status.setStyleSheet("color: #52c41a;")
        self._populate_all()

    def _save_to_yaml(self):
        """直接保存 self._all_tasks 到 YAML 文件"""
        # 读取现有文件，保留非任务列表的配置项
        existing = {}
        if os.path.exists(TASK_YAML_PATH):
            try:
                with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
                    existing = yaml.safe_load(f) or {}
            except Exception:
                pass
        if not isinstance(existing, dict):
            existing = {}

        # 移除所有旧的任务列表条目（值是 list 的键）
        old_task_keys = [k for k, v in existing.items() if isinstance(v, list)]
        for k in old_task_keys:
            existing.pop(k, None)

        # 写入当前所有任务
        for arm_name, tasks in self._all_tasks.items():
            if tasks:  # 只写入非空列表
                existing[arm_name] = [_reorder_task(t) for t in tasks]

        os.makedirs(os.path.dirname(TASK_YAML_PATH), exist_ok=True)
        with open(TASK_YAML_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(existing, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    def _populate_all(self):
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
        if self._all_tasks:
            self._current_arm = self.arm_combo.currentText()
            self._populate_task_table()
        else:
            self.task_table.setRowCount(0)
            self._clear_detail()
            self.stats_label.setText("")
            self._set_crud_enabled(False)

    def _populate_task_table(self):
        from interfaces.YOLO.labels import get_label
        arm = self._current_arm
        tasks = self._all_tasks.get(arm, [])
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
            is_active = task.get("active", True)
            active_text = "✓" if is_active else "—"
            for col, val in enumerate([tid, action, target, class_display, place, active_text]):
                item = QTableWidgetItem(val)
                if not is_active:
                    item.setForeground(QColor("#bfbfbf"))
                    item.setBackground(QBrush(QColor("#fafafa")))
                self.task_table.setItem(i, col, item)
        total = len(tasks)
        active_count = sum(1 for t in tasks if t.get("active", True))
        actions = set(str(t.get("action", "")) for t in tasks)
        classes = set(str(t.get("target_class_id", "")) for t in tasks)
        self.stats_label.setText(f"任务总数: {total}（活跃: {active_count}）\n动作类型: {', '.join(a for a in actions if a) or '-'}\n目标类别: {', '.join(c for c in classes if c) or '-'}")

    # ══════════════════════════════════════════════════════════
    # 交互
    # ══════════════════════════════════════════════════════════
    def _on_arm_changed(self, name: str):
        if name == "(无任务)" or not name:
            return
        self._current_arm = name
        self._populate_task_table()
        self._clear_detail()

    def _make_detail_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(self._f(12, 400))
        lbl.setStyleSheet("color: #8c8c8c; background: transparent;")
        return lbl

    def _on_task_selected(self):
        arm = self._current_arm
        tasks = self._all_tasks.get(arm, [])
        rows = self.task_table.selectionModel().selectedRows()
        if not rows or not tasks:
            self._clear_detail(); self._set_crud_enabled(False); return
        row = rows[0].row()
        if row >= len(tasks):
            self._clear_detail(); self._set_crud_enabled(False); return
        task = tasks[row]
        from interfaces.YOLO.labels import get_label
        for key in self._detail_labels:
            val = task.get(key, "—")
            if key == "target_class_id":
                try:
                    cid = int(val)
                    val = f"[{cid}] {get_label(cid)}" if cid >= 0 else str(val)
                except (ValueError, TypeError):
                    pass
            if key == "active":
                val = "✓ 是" if val else "— 否"
            self._detail_labels[key].setText(str(val) if val is not None else "—")
        self._set_crud_enabled(True)

    def _clear_detail(self):
        for lbl in self._detail_labels.values():
            lbl.setText("—")

    def _set_crud_enabled(self, enabled: bool):
        self.edit_btn.setEnabled(enabled)
        self.delete_btn.setEnabled(enabled)
        self.toggle_active_btn.setEnabled(enabled)

    def _selected_row(self) -> int:
        rows = self.task_table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _add_task(self):
        arm = self._current_arm
        if not arm or arm == "(无任务)":
            QMessageBox.warning(self, "提示", "请先选择一个机械臂。"); return

        # 先弹出编辑对话框让用户填写任务信息
        dlg = TaskEditDialog(self)
        if dlg.exec_() != QDialog.Accepted:
            return
        new_task = dlg.get_task()
        if not new_task.get("task_id"):
            QMessageBox.warning(self, "提示", "任务ID 不能为空。"); return

        tasks = self._all_tasks.get(arm, [])
        active_count = sum(1 for t in tasks if t.get("active", True))
        if active_count >= 4:
            # 需要停用现有活跃任务 → 弹出选择对话框
            to_deactivate = self._ask_deactivate(tasks, arm, 1)
            if to_deactivate is None:
                return  # 用户取消
            for idx in to_deactivate:
                if 0 <= idx < len(tasks):
                    tasks[idx]["active"] = False
            new_task["active"] = True
        else:
            new_task["active"] = True

        if arm not in self._all_tasks:
            self._all_tasks[arm] = []
        self._all_tasks[arm].append(new_task)
        self._save_to_yaml()
        self._populate_task_table()

    def _ask_deactivate(self, tasks: list, arm_name: str, needed: int):
        """弹出对话框让用户选择要停用的活跃任务。返回选中索引列表或 None（取消）。"""
        active_tasks = [(i, t) for i, t in enumerate(tasks) if t.get("active", True)]

        dlg = QDialog(self)
        dlg.setWindowTitle(f"选择要停用的任务 — {arm_name}")
        dlg.setMinimumSize(460, 280)
        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 16, 20, 16)

        hint = QLabel(f"⚠ {arm_name} 已有 4 个活跃任务（上限）。\n请选择要停用的任务，新任务将替代它：")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #d46b08; font-size: 13px; padding: 8px; background: #fff7e6; border-radius: 8px;")
        layout.addWidget(hint)

        cb_widget = QWidget()
        cb_layout = QVBoxLayout(cb_widget)
        cb_layout.setSpacing(4)
        cb_layout.setContentsMargins(0, 0, 0, 0)
        checkboxes = []
        for i, (idx, task) in enumerate(active_tasks):
            tid = str(task.get("task_id", f"#{idx}"))
            action = str(task.get("action", "-"))
            cb = QCheckBox(f"任务 [{tid}] — {action}")
            cb.setStyleSheet("font-size: 12px; color: #334155;")
            cb_layout.addWidget(cb)
            checkboxes.append((cb, idx))
        cb_widget.setStyleSheet("background: #fafafa; border: 1px solid #f0f0f0; border-radius: 8px; padding: 8px;")
        layout.addWidget(cb_widget, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("background: transparent; color: #8c8c8c; border: 1px solid #e8e8e8; border-radius: 8px; padding: 10px 20px;")
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(cancel_btn)
        btn_row.addStretch()
        confirm_btn = QPushButton("确认停用")
        confirm_btn.setStyleSheet("background: #fa8c16; color: #ffffff; border: none; border-radius: 8px; padding: 10px 20px; font-weight: 600;")
        btn_row.addWidget(confirm_btn)
        layout.addLayout(btn_row)

        selected_indices = []

        def on_confirm():
            selected = [idx for cb, idx in checkboxes if cb.isChecked()]
            if len(selected) < needed:
                QMessageBox.warning(dlg, "提示", f"请至少选择 {needed} 个任务停用。")
                return
            selected_indices.extend(selected)
            dlg.accept()

        confirm_btn.clicked.connect(on_confirm)

        if dlg.exec_() != QDialog.Accepted:
            return None
        return selected_indices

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
            QMessageBox.warning(self, "提示", "任务ID 不能为空。"); return
        # 直接修改内存中的任务
        old_task.clear()
        old_task.update(updated)
        # 保存到文件
        self._save_to_yaml()
        # 从内存刷新显示（不从文件重读，避免覆盖）
        self._populate_task_table()
        self._on_task_selected()  # 刷新详情面板

    def _delete_task(self):
        arm = self._current_arm
        row = self._selected_row()
        if row < 0 or not arm:
            return
        tasks = self._all_tasks.get(arm, [])
        if row >= len(tasks):
            return
        tid = tasks[row].get("task_id", f"#{row}")
        ret = QMessageBox.question(self, "确认删除", f"确定要删除任务 [{tid}] 吗？", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        del tasks[row]
        if not tasks:
            del self._all_tasks[arm]
        self._save_to_yaml()
        self._populate_task_table()
        self._clear_detail()

    def _toggle_active(self):
        """切换选中任务的活跃状态"""
        arm = self._current_arm
        row = self._selected_row()
        if row < 0 or not arm:
            return
        tasks = self._all_tasks.get(arm, [])
        if row >= len(tasks):
            return
        task = tasks[row]
        current_active = task.get("active", True)
        if current_active:
            task["active"] = False
        else:
            # 检查是否已有4个活跃任务
            active_count = sum(1 for t in tasks if t.get("active", True))
            if active_count >= 4:
                QMessageBox.warning(self, "超出限制", f"机械臂 {arm} 已有 4 个活跃任务（上限）。\n请先停用一个活跃任务。")
                return
            task["active"] = True
        self._save_to_yaml()
        self._populate_task_table()

    def set_arm_list(self, arm_list: list):
        self.refresh()

    # ══════════════════════════════════════════════════════════
    def _f(self, size, weight=400):
        f = QFont("Inter, PingFang SC, Microsoft YaHei UI", size)
        f.setWeight(weight)
        return f

    def close(self):
        pass
