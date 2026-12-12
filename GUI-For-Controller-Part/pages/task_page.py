"""
机械臂任务调度页 — 现代卡片式
读取 ~/.smartarm/arm_tasks.yml，支持增删改查
"""
import copy
from datetime import datetime
from pathlib import Path
from task_store import (
    MAX_ACTIVE, TASK_ERRORS, active_count, is_active, read_tasks, save_changes, task_path,
)
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QComboBox, QMessageBox, QSplitter, QFrame,
    QDialog, QFormLayout, QDialogButtonBox, QSpinBox, QCheckBox
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QColor, QBrush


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
        self._widgets = {}
        # 旧任务也可能缺少只读的 ID，保存时补齐。
        if task is None:
            task = {"action": "pick", "speed": 40, "active": True}
        if not task.get("task_id"):
            task = dict(task, task_id=f"task_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}")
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
        for key, label, typ, default in TASK_FIELDS:
            val = task.get(key)
            if val is None:
                val = default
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
                w.setCurrentIndex(0 if is_active(task) else 1)
            else:
                w.setText(str(val) if val else "")

    def get_task(self) -> dict:
        # 从原始任务复制，保留运行时字段（如 position）
        task = dict(self._task) if self._task else {}
        for key, label, typ, _ in TASK_FIELDS:
            w = self._widgets.get(key)
            if w is None:
                continue
            if typ in ("label", "place", bool):
                task[key] = w.currentData()
            elif typ == int:
                task[key] = w.value()
            else:
                task[key] = w.text().strip()
        return task


class TaskPage(QWidget):
    """机械臂任务调度"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_tasks: dict = {}
        self._known_arms = set()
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
        self.path_label = desc = QLabel(f"任务配置文件 · {task_path()}")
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
                self.add_btn = btn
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
        self.task_table.setSelectionMode(QTableWidget.SingleSelection)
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
        path = Path(task_path())
        self.path_label.setText(f"任务配置文件 · {path}")
        try:
            tasks = read_tasks()
            ts = datetime.fromtimestamp(path.stat().st_mtime).strftime("%H:%M:%S") if path.exists() else "尚未保存"
        except TASK_ERRORS as exc:
            self.file_status.setText(f"⚠ 读取失败: {exc}")
            self.file_status.setStyleSheet("color: #f5222d;")
            self._all_tasks = {}
            self._populate_all([])
            return

        total = sum(len(v) for v in tasks.values())
        active = sum(active_count(v) for v in tasks.values())
        arms = sorted(set(tasks) | self._known_arms)
        self.file_status.setText(f"● {len(arms)} 台 · {total} 个任务（{active} 活跃）· {ts}")
        self.file_status.setStyleSheet("color: #52c41a;")
        # 定时刷新不应打断用户选择。
        if tasks == self._all_tasks and arms and arms == [
            self.arm_combo.itemText(i) for i in range(self.arm_combo.count())
        ]:
            return
        self._all_tasks = tasks
        self._populate_all(arms)

    def _save_arm(self, arm, tasks, snapshot):
        save_changes(self, {arm: [_reorder_task(t) for t in tasks]}, snapshot)
        self.refresh()

    def _populate_all(self, arms):
        current = self.arm_combo.currentText()
        self.arm_combo.blockSignals(True)
        self.arm_combo.clear()
        self.arm_combo.addItems(arms or ["(无任务)"])
        if current in arms:
            self.arm_combo.setCurrentText(current)
        self.arm_combo.blockSignals(False)
        self.add_btn.setEnabled(bool(arms))
        self._current_arm = self.arm_combo.currentText() if arms else ""
        self._populate_task_table()

    def _populate_task_table(self):
        from interfaces.YOLO.labels import get_label
        arm = self._current_arm
        tasks = self._all_tasks.get(arm, [])
        self.task_table.clearSelection()
        self._clear_detail()
        self._set_crud_enabled(False)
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
            enabled = is_active(task)
            active_text = "✓" if enabled else "—"
            for col, val in enumerate([tid, action, target, class_display, place, active_text]):
                item = QTableWidgetItem(val)
                if not enabled:
                    item.setForeground(QColor("#bfbfbf"))
                    item.setBackground(QBrush(QColor("#fafafa")))
                self.task_table.setItem(i, col, item)
        total = len(tasks)
        enabled_count = active_count(tasks)
        actions = set(str(t.get("action", "")) for t in tasks)
        classes = set(str(t.get("target_class_id", "")) for t in tasks)
        self.stats_label.setText(f"任务总数: {total}（活跃: {enabled_count}）\n动作类型: {', '.join(a for a in actions if a) or '-'}\n目标类别: {', '.join(c for c in classes if c) or '-'}")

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
                val = "✓ 是" if is_active(task) else "— 否"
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

        snapshot = self._all_tasks
        dlg = TaskEditDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            self._apply_edit(arm, snapshot, dlg.get_task())

    def _apply_edit(self, arm, snapshot, task, row=None):
        tasks = copy.deepcopy(snapshot.get(arm, []))
        if not task.get("task_id"):
            QMessageBox.warning(self, "提示", "任务ID 不能为空。")
            return
        if row is None or not is_active(tasks[row]):
            needed = active_count(tasks) + int(is_active(task)) - MAX_ACTIVE
            if is_active(task) and needed > 0:
                indices = self._ask_deactivate(tasks, arm, needed)
                if indices is None:
                    return
                for idx in indices:
                    tasks[idx]["active"] = False
        if row is None:
            tasks.append(task)
        else:
            tasks[row] = task
        self._save_arm(arm, tasks, snapshot)

    def _ask_deactivate(self, tasks: list, arm_name: str, needed: int):
        """弹出对话框让用户选择要停用的活跃任务。返回选中索引列表或 None（取消）。"""
        active_tasks = [(i, t) for i, t in enumerate(tasks) if is_active(t)]

        dlg = QDialog(self)
        dlg.setWindowTitle(f"选择要停用的任务 — {arm_name}")
        dlg.setMinimumSize(460, 280)
        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 16, 20, 16)

        hint = QLabel(f"⚠ {arm_name} 已有 {len(active_tasks)} 个活跃任务。\n请至少选择 {needed} 个任务停用：")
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
        snapshot = self._all_tasks
        dlg = TaskEditDialog(self, task=tasks[row])
        if dlg.exec_() == QDialog.Accepted:
            self._apply_edit(arm, snapshot, dlg.get_task(), row)

    def _delete_task(self):
        arm = self._current_arm
        row = self._selected_row()
        if row < 0 or not arm:
            return
        tasks = self._all_tasks.get(arm, [])
        if row >= len(tasks):
            return
        snapshot = self._all_tasks
        tid = tasks[row].get("task_id", f"#{row}")
        ret = QMessageBox.question(self, "确认删除", f"确定要删除任务 [{tid}] 吗？", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self._save_arm(arm, tasks[:row] + tasks[row + 1:], snapshot)

    def _toggle_active(self):
        """切换选中任务的活跃状态"""
        arm = self._current_arm
        row = self._selected_row()
        if row < 0 or not arm:
            return
        tasks = self._all_tasks.get(arm, [])
        if row >= len(tasks):
            return
        tasks = copy.deepcopy(tasks)
        if not is_active(tasks[row]) and active_count(tasks) >= MAX_ACTIVE:
            QMessageBox.warning(self, "超出限制", f"机械臂 {arm} 已达活跃上限，请先停用一个任务。")
            return
        tasks[row]["active"] = not is_active(tasks[row])
        self._save_arm(arm, tasks, self._all_tasks)

    def set_arm_list(self, arm_list: list):
        self._known_arms = {name for name in arm_list if name and name != "arm_default"}
        self.refresh()

    # ══════════════════════════════════════════════════════════
    def _f(self, size, weight=400):
        f = QFont("Inter, PingFang SC, Microsoft YaHei UI", size)
        f.setWeight(weight)
        return f
