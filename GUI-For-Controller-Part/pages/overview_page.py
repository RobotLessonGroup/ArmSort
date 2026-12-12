"""
总览页 — 现代卡片式仪表盘
三卡片: 状态列表 | 离线机械臂 | 未注册机械臂

未注册 = /global_arm_status 在线 − arm_tasks.yml 已配置

卡片3 动态状态:
  状态A (空): 绿色勾 + "所有在线机械臂均已注册"
  状态B (检测到): 黄色计数徽章 + 设备列表(名称/IP/状态/快速注册/忽略)
"""
import copy
import logging
from task_store import (
    MAX_ACTIVE, TASK_ERRORS, active_count, is_active, read_tasks, save_changes, store, task_path,
)

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QTableWidget, QTableWidgetItem, QHeaderView, QSizePolicy,
    QPushButton, QListWidget, QListWidgetItem, QDialog,
    QComboBox, QSplitter, QMessageBox, QScrollArea, QCheckBox
)
from PyQt5.QtCore import Qt, QTimer, QSize
from PyQt5.QtGui import QFont, QColor

from interfaces.Communication.status_controller import GlobalStatusController

logger = logging.getLogger(__name__)

# ── 莫兰迪色系 ──────────────────────────────────────────────
MORANDI = {
    "AVAILABLE":   ("#f6ffed", "#52c41a"),
    "ONLINE":      ("#f6ffed", "#52c41a"),
    "OFFLINE":     ("#f5f5f5", "#8c8c8c"),
    "MAINTENANCE": ("#fff7e6", "#fa8c16"),
    "RECOVERY":    ("#e6f7ff", "#1890ff"),
    "BUSY":        ("#f9f0ff", "#722ed1"),
    "Stop":        ("#fff1f0", "#f5222d"),
    "FAULT":       ("#fff1f0", "#f5222d"),
}

CARD_STYLE = """
    QFrame#OverviewCard {
        background: #ffffff;
        border: 1px solid #f0f0f0;
        border-radius: 12px;
    }
"""
TABLE_STYLE = """
    QTableWidget { background: transparent; border: none; gridline-color: #f5f5f5; font-size: 13px; }
    QTableWidget::item { padding: 10px 12px; border-bottom: 1px solid #fafafa; }
    QHeaderView::section { background: #fafafa; color: #8c8c8c; border: none; border-bottom: 1px solid #f0f0f0; padding: 10px 12px; font-size: 12px; font-weight: 600; }
"""


# ══════════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════════
# 按任务重分配弹窗
# ══════════════════════════════════════════════════════════════
class TaskReassignPerTaskDialog(QDialog):
    """以 task 为单位，将离线机械臂的任务逐一分配至其他臂"""

    def __init__(self, arm_id: str, parent=None):
        super().__init__(parent)
        self._arm_id = arm_id
        self._tasks = []
        self._target_arms = []
        self._combos = []
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        self.setWindowTitle(f"重分配任务 — {self._arm_id}")
        self.setMinimumSize(560, 400)
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(24, 20, 24, 20)

        hint = QLabel(f"⚠ {self._arm_id} 当前离线。请将其任务逐一分配至其他机械臂。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #d46b08; font-size: 13px; padding: 8px; background: #fff7e6; border-radius: 8px;")
        layout.addWidget(hint)

        # 任务列表 + 目标选择
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self._task_container = QWidget()
        self._task_container.setStyleSheet("background: transparent;")
        self._task_layout = QVBoxLayout(self._task_container)
        self._task_layout.setSpacing(8)
        scroll.setWidget(self._task_container)
        layout.addWidget(scroll, 1)

        # 按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        cancel = QPushButton("取消")
        cancel.setStyleSheet("background: transparent; color: #8c8c8c; border: 1px solid #e8e8e8; border-radius: 8px; padding: 10px 20px; font-size: 13px;")
        cancel.clicked.connect(self.reject)
        btn_row.addWidget(cancel)
        btn_row.addStretch()
        confirm = QPushButton("确认重分配")
        confirm.setStyleSheet("background: #1890ff; color: #ffffff; border: none; border-radius: 8px; padding: 10px 20px; font-size: 13px; font-weight: 600;")
        self.confirm = confirm
        confirm.clicked.connect(self._on_confirm)
        btn_row.addWidget(confirm)
        layout.addLayout(btn_row)

    def _load_data(self):
        try:
            all_tasks = read_tasks()
        except TASK_ERRORS as exc:
            self._task_layout.addWidget(QLabel(f"任务读取失败: {exc}"))
            self.confirm.setEnabled(False)
            return
        self._snapshot = all_tasks
        self._tasks = all_tasks.get(self._arm_id, [])
        if not self._tasks:
            self._task_layout.addWidget(QLabel("当前没有需要转移的任务"))
            self.confirm.setEnabled(False)
            return
        # 获取在线臂集合（用于标注）
        online_arms = set()
        parent = self.parent()
        if parent and hasattr(parent, 'status_ctrl') and parent.status_ctrl:
            try:
                for aid, d in parent.status_ctrl.get_all_statuses().items():
                    if d.get("connection") == "AVAILABLE":
                        online_arms.add(aid)
            except Exception:
                pass

        # 构建目标臂列表并标注活跃任务数+在线状态
        target_info = []
        for a in sorted(all_tasks.keys()):
            if a == self._arm_id:
                continue
            task_list = all_tasks.get(a, [])
            active_cnt = active_count(task_list)
            target_info.append((a, active_cnt, a in online_arms))
        self._target_arms_info = target_info  # [(name, active_count, is_online), ...]
        self._target_arms = [a for a, _, _ in target_info]

        if not self._target_arms:
            self.confirm.setEnabled(False)
            empty = QLabel("没有其他可用机械臂")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet("color: #8c8c8c; padding: 20px;")
            self._task_layout.addWidget(empty)
            return

        for task in self._tasks:
            row = QWidget()
            row.setStyleSheet("background: #fafafa; border: 1px solid #f0f0f0; border-radius: 8px;")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 8, 12, 8)
            rl.setSpacing(10)

            tid = task.get("task_id", "?")
            action = task.get("action", "?")
            task_label = QLabel(f"任务 [{tid}]  {action}")
            task_label.setStyleSheet("color: #334155; font-size: 12px; background: transparent; border: none;")
            rl.addWidget(task_label)
            rl.addStretch()

            rl.addWidget(QLabel("→"))
            rl.itemAt(rl.count()-1).widget().setStyleSheet("color: #8c8c8c; background: transparent;")

            combo = QComboBox()
            for name, active_cnt, is_online in sorted(self._target_arms_info, key=lambda info: not info[2]):
                free = 4 - active_cnt
                online_mark = "🟢" if is_online else "🔴"
                combo.addItem(f"{online_mark} {name} （活跃 {active_cnt}/4，空闲 {max(0, free)}）", name)
            combo.setStyleSheet("""
                QComboBox { background: #ffffff; border: 1px solid #e8e8e8; border-radius: 6px; padding: 4px 8px; font-size: 12px; }
            """)
            self._combos.append(combo)
            rl.addWidget(combo)

            self._task_layout.addWidget(row)

    def _on_confirm(self):
        if not self._tasks or not self._target_arms:
            self.accept()
            return

        # 同一任务即使没有 ID 也只移动一次；已停用任务不应因转移而自动启用。
        incoming = {}
        for task, combo in zip(self._tasks, self._combos):
            incoming.setdefault(combo.currentData(), []).append(task)

        updates = {self._arm_id: []}
        for target, tasks in incoming.items():
            current = copy.deepcopy(self._snapshot[target])
            if active_count(tasks) > MAX_ACTIVE:
                QMessageBox.warning(self, "超出限制", "请将活跃任务分配到更多机械臂。")
                return
            excess = active_count(current) + active_count(tasks) - MAX_ACTIVE
            if excess > 0:
                indices = self._select_tasks_to_deactivate(current, target, excess, self)
                if indices is None:
                    return
                for idx in indices:
                    current[idx]["active"] = False
            updates[target] = current + tasks
        if not save_changes(self, updates, self._snapshot):
            return

        QMessageBox.information(self, "重分配完成", f"已将 {self._arm_id} 的任务分配至其他机械臂。")
        self.accept()

    @staticmethod
    def _f(size, w=400):
        f = QFont("Inter, PingFang SC, Microsoft YaHei UI", size)
        f.setWeight(w)
        return f

    @staticmethod
    def _select_tasks_to_deactivate(tasks: list, target_arm: str, needed: int, parent=None) -> list:
        """弹出对话框让用户选择要停用的活跃任务。
        返回被选中停用的任务索引列表，若用户取消则返回 None。"""
        active_tasks = [(i, t) for i, t in enumerate(tasks) if is_active(t)]

        dlg = QDialog(parent)
        dlg.setWindowTitle(f"选择要停用的任务 — {target_arm}")
        dlg.setMinimumSize(500, 320)
        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 16, 20, 16)

        hint = QLabel(f"⚠ {target_arm} 已有 {len(active_tasks)} 个活跃任务，需要停用至少 {needed} 个以腾出位置。\n请勾选要停用的任务：")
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
        confirm_btn = QPushButton(f"停用选中（需≥{needed}）")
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


# ══════════════════════════════════════════════════════════════
# 总览页
# ══════════════════════════════════════════════════════════════
class OverviewPage(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.status_ctrl = None
        self._ignored_arms: set = set()
        self._prev_statuses: dict = {}  # arm_id → connection 状态 (用于检测状态变化)
        self._auto_reassigned_arms: set = set()  # 已自动重分配的离线臂
        # 流水线空闲检测
        self._pipeline_idle: bool = False  # 当前是否判定为空闲
        self._idle_first_check: dict | None = None  # 第一次检测快照 {arm_id: connection, ...}
        self._idle_check_pending: bool = False  # 是否正在等待3秒确认

        self._build_ui()
        self._start_timer()
        self._init_status_ctrl()
        # 初始刷新（不等定时器）
        QTimer.singleShot(200, self._refresh)

    def _init_status_ctrl(self):
        try:
            self.status_ctrl = GlobalStatusController()
        except Exception as e:
            print(f"[OverviewPage] {e}")

    # ══════════════════════════════════════════════════════════
    # UI 构建
    # ══════════════════════════════════════════════════════════
    def _build_ui(self):
        # 外层布局：只放一个 QScrollArea
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        # 内容容器
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        layout.addWidget(self._build_page_header())

        # 水平分割器：左侧状态卡片 | 右侧离线+未注册（可拖拽调整大小）
        h_splitter = QSplitter(Qt.Horizontal)
        h_splitter.setHandleWidth(4)
        h_splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")
        h_splitter.addWidget(self._build_status_card())

        v_splitter = QSplitter(Qt.Vertical)
        v_splitter.setHandleWidth(4)
        v_splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")
        v_splitter.addWidget(self._build_stats_card())
        v_splitter.addWidget(self._build_unregistered_card())

        h_splitter.addWidget(v_splitter)
        h_splitter.setSizes([600, 300])
        v_splitter.setSizes([200, 200])

        # 确保卡片有足够的最小高度
        h_splitter.setMinimumHeight(300)

        layout.addWidget(h_splitter, 1)

        scroll.setWidget(content)
        outer_layout.addWidget(scroll)

    def _build_page_header(self) -> QWidget:
        c = QWidget()
        c.setStyleSheet("background: transparent;")
        h = QHBoxLayout(c); h.setContentsMargins(0, 0, 0, 0)
        t = QLabel("总览"); t.setFont(self._f(22, 700)); t.setStyleSheet("color: #262626; background: transparent;")
        s = QLabel("·"); s.setFont(self._f(14, 400)); s.setStyleSheet("color: #bfbfbf; padding: 0 8px; background: transparent;")
        st = QLabel("实时状态 · 离线机械臂 · 未注册机械臂"); st.setFont(self._f(13, 400)); st.setStyleSheet("color: #8c8c8c; background: transparent;")
        h.addWidget(t); h.addWidget(s); h.addWidget(st); h.addStretch()

        # 流水线状态概览
        self._pipeline_status_label = QLabel("流水线: 运行中")
        self._pipeline_status_label.setFont(self._f(12, 600))
        self._pipeline_status_label.setStyleSheet(
            "color: #8c8c8c; background: #fafafa; border: 1px solid #f0f0f0; "
            "border-radius: 8px; padding: 6px 14px;"
        )
        h.addWidget(self._pipeline_status_label)
        return c

    def _make_card(self, title_text: str) -> tuple:
        card = QFrame()
        card.setObjectName("OverviewCard")
        card.setStyleSheet(CARD_STYLE)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(12)
        return card, cl

    def _card_title_row(self, layout, title_text: str, badge_text: str = "", show_divider: bool = True):
        tr = QHBoxLayout()
        lbl = QLabel(title_text); lbl.setFont(self._f(14, 600)); lbl.setStyleSheet("color: #262626; background: transparent; border: none;")
        tr.addWidget(lbl)
        if badge_text:
            badge = QLabel(badge_text)
            badge.setStyleSheet("background: #fff7e6; color: #d46b08; font-size: 11px; font-weight: 600; border-radius: 10px; padding: 2px 10px;")
            tr.addWidget(badge)
        tr.addStretch()
        layout.addLayout(tr)
        if show_divider:
            sep = QFrame(); sep.setFrameShape(QFrame.HLine); sep.setStyleSheet("background: #f0f0f0; max-height: 1px; border: none;")
            layout.addWidget(sep)

    # ── 卡片1: 机械臂状态 ──
    def _build_status_card(self) -> QFrame:
        card, cl = self._make_card("")
        self._card_title_row(cl, "机械臂状态")
        self.status_table = QTableWidget(0, 3)
        self.status_table.setHorizontalHeaderLabels(["机械臂", "连接", "运行状态"])
        self.status_table.setStyleSheet(TABLE_STYLE)
        self.status_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.status_table.verticalHeader().setVisible(False)
        self.status_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.status_table.setShowGrid(False)
        self.status_table.verticalHeader().setDefaultSectionSize(44)
        cl.addWidget(self.status_table, 1)
        return card

    # ── 卡片2: 离线机械臂 ──
    def _build_stats_card(self) -> QFrame:
        card, cl = self._make_card("")
        cl.setContentsMargins(20, 14, 20, 14)
        cl.setSpacing(6)

        self._card_title_row(cl, "离线机械臂", show_divider=False)

        self._offline_list = QListWidget()
        self._offline_list.setStyleSheet("QListWidget { background: transparent; border: none; outline: none; }")
        self._offline_list.setSpacing(4)
        cl.addWidget(self._offline_list, 1)

        self._offline_empty = QLabel("")
        self._offline_empty.setAlignment(Qt.AlignCenter)
        self._offline_empty.setFont(self._f(13))
        self._offline_empty.setStyleSheet("color: #8c8c8c; background: transparent;")
        self._offline_empty.setWordWrap(True)
        cl.addWidget(self._offline_empty)
        self._offline_empty.setVisible(False)

        return card

    def _build_offline_row(self, arm_id: str, conn: str) -> QWidget:
        row = QWidget()
        row.setStyleSheet("background: #fafafa; border: 1px solid #f0f0f0; border-radius: 8px;")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(12, 8, 12, 8)
        rl.setSpacing(8)

        dot = QLabel("●")
        dot.setFont(self._f(10))
        dot_color = "#fa8c16" if conn == "MAINTENANCE" else "#f5222d" if conn in ("Stop", "OFFLINE") else "#8c8c8c"
        dot.setStyleSheet(f"color: {dot_color}; background: transparent; border: none;")
        rl.addWidget(dot)

        name_lbl = QLabel(arm_id)
        name_lbl.setFont(self._f(12, 500))
        name_lbl.setStyleSheet("color: #334155; background: transparent; border: none;")
        rl.addWidget(name_lbl)

        badge = QLabel(conn or "OFFLINE")
        badge.setFont(self._f(10, 600))
        bg, fg = MORANDI.get(conn, ("#f5f5f5", "#8c8c8c"))
        badge.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 4px; padding: 2px 8px;")
        rl.addWidget(badge)

        rl.addStretch()

        is_auto = arm_id in self._auto_reassigned_arms
        btn_text = "调整自动安排" if is_auto else "重分配任务"
        btn = QPushButton(btn_text)
        btn.setStyleSheet("""
            QPushButton { background: #1890ff; color: #ffffff; border: none; border-radius: 6px; padding: 6px 12px; font-size: 11px; font-weight: 600; }
            QPushButton:hover { background: #40a9ff; }
        """)
        if is_auto:
            btn.clicked.connect(lambda checked, aid=arm_id: self._on_adjust_auto_reassign(aid))
        else:
            btn.clicked.connect(lambda checked, aid=arm_id: self._on_reassign_tasks(aid))
        rl.addWidget(btn)

        return row

    # ── 卡片3: 未注册机械臂 ──
    def _build_unregistered_card(self) -> QFrame:
        card, cl = self._make_card("")

        # 标题行（含徽章 + 模拟按钮）
        tr = QHBoxLayout()
        lbl = QLabel("未注册机械臂"); lbl.setFont(self._f(14, 600)); lbl.setStyleSheet("color: #262626; background: transparent; border: none;")
        tr.addWidget(lbl)
        self._unreg_badge = QLabel("")
        self._unreg_badge.setStyleSheet("background: #fff7e6; color: #d46b08; font-size: 11px; font-weight: 600; border-radius: 10px; padding: 2px 10px;")
        self._unreg_badge.setVisible(False)
        tr.addWidget(self._unreg_badge)
        tr.addStretch()
        cl.addLayout(tr)

        sep = QFrame(); sep.setFrameShape(QFrame.HLine); sep.setStyleSheet("background: #f0f0f0; max-height: 1px; border: none;")
        cl.addWidget(sep)

        # 状态 A: 空状态（绿色勾）
        self._empty_widget = QWidget()
        self._empty_widget.setStyleSheet("background: transparent;")
        ev = QVBoxLayout(self._empty_widget)
        ev.setAlignment(Qt.AlignCenter)
        ev.setSpacing(8)
        check = QLabel("✔"); check.setFont(self._f(28, 700)); check.setAlignment(Qt.AlignCenter); check.setStyleSheet("color: #52c41a; background: transparent;")
        ev.addWidget(check)
        empty_text = QLabel("所有在线机械臂均已注册"); empty_text.setFont(self._f(12)); empty_text.setAlignment(Qt.AlignCenter); empty_text.setStyleSheet("color: #8c8c8c; background: transparent;")
        ev.addWidget(empty_text)
        cl.addWidget(self._empty_widget, 1)

        # 状态 B: 设备列表
        self._list_container = QWidget()
        self._list_container.setStyleSheet("background: transparent;")
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(6)
        self._list_layout.addStretch()
        cl.addWidget(self._list_container, 1)
        self._list_container.setVisible(False)

        return card

    # ══════════════════════════════════════════════════════════
    # 设备行组件
    # ══════════════════════════════════════════════════════════
    def _build_device_row(self, name: str, ip: str = "—", port: str = "—") -> QFrame:
        """创建一条未注册设备行"""
        row = QFrame()
        row.setStyleSheet("""
            QFrame#UnregRow { background: #fafafa; border: 1px solid #f0f0f0; border-radius: 10px; }
            QFrame#UnregRow:hover { background: #f5f5f5; border-color: #e8e8e8; }
        """)
        row.setObjectName("UnregRow")
        row.setFixedHeight(52)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(12, 6, 12, 6)
        rl.setSpacing(10)

        # 名称
        name_lbl = QLabel(f"⚡ {name}")
        name_lbl.setFont(self._f(12, 600))
        name_lbl.setStyleSheet("color: #262626; background: transparent; border: none;")
        name_lbl.setMinimumWidth(100)
        rl.addWidget(name_lbl)

        # IP 信息
        ip_lbl = QLabel(f"{ip}:{port}" if port and port != "—" else ip)
        ip_lbl.setFont(self._f(11))
        ip_lbl.setStyleSheet("color: #bfbfbf; background: transparent; border: none;")
        rl.addWidget(ip_lbl)

        rl.addStretch()

        # 状态标签
        badge = QLabel("未注册")
        badge.setFont(self._f(10, 600))
        badge.setStyleSheet("background: #fff7e6; color: #d46b08; border-radius: 4px; padding: 2px 8px;")
        rl.addWidget(badge)

        # 快速注册按钮
        reg_btn = QPushButton("⚡ 快速注册")
        reg_btn.setStyleSheet("""
            QPushButton { background: #1890ff; color: #ffffff; border: none; border-radius: 6px; padding: 6px 14px; font-size: 11px; font-weight: 600; }
            QPushButton:hover { background: #40a9ff; }
        """)
        reg_btn.clicked.connect(lambda: self._on_quick_register(name, ip, port))
        rl.addWidget(reg_btn)

        # 忽略按钮
        ignore_btn = QPushButton("忽略")
        ignore_btn.setStyleSheet("""
            QPushButton { background: transparent; color: #bfbfbf; border: none; padding: 6px 8px; font-size: 11px; }
            QPushButton:hover { color: #8c8c8c; }
        """)
        ignore_btn.clicked.connect(lambda: self._on_ignore(name))
        rl.addWidget(ignore_btn)

        return row

    # ══════════════════════════════════════════════════════════
    # 交互
    # ══════════════════════════════════════════════════════════
    def _on_quick_register(self, name: str, ip: str = "—", port: str = "—"):
        """快速注册 → 打开任务分配弹窗"""
        device_info = {"name": name, "serial_no": name, "ip": ip, "port": port}
        from dialogs.task_assign_dialog import TaskAssignDialog
        dlg = TaskAssignDialog(device_info, self)
        if dlg.exec_():
            self._refresh_unregistered()

    def _on_ignore(self, name: str):
        """暂时忽略"""
        self._ignored_arms.add(name)
        self._refresh_unregistered()

    # ══════════════════════════════════════════════════════════
    # 定时刷新
    # ══════════════════════════════════════════════════════════
    def _start_timer(self):
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._refresh)
        self.timer.start()

    def _refresh(self):
        self._check_status_alerts()
        self._check_pipeline_idle()
        self._refresh_status_table()
        self._refresh_stats()
        self._refresh_unregistered()

    def _check_pipeline_idle(self):
        """检测流水线是否空闲：只关注 BUSY / AVAILABLE 的臂，忽略其他状态。
        若所有关注臂均为 AVAILABLE 且 3 秒后仍一致则判定为空闲。"""
        if not self.status_ctrl:
            return

        try:
            all_status = self.status_ctrl.get_all_statuses()
        except Exception:
            return

        if not all_status:
            self._reset_idle_state()
            return

        # 只看 BUSY 和 AVAILABLE，忽略其他
        relevant = {
            aid: d.get("connection")
            for aid, d in all_status.items()
            if d.get("connection") in ("AVAILABLE", "BUSY")
        }

        if not relevant:
            self._reset_idle_state()
            return

        all_available = all(v == "AVAILABLE" for v in relevant.values())

        if not all_available:
            self._reset_idle_state()
            return

        # 已经判定为空闲且状态未变 → 保持空闲
        if self._pipeline_idle:
            return

        # 所有关注臂都是 AVAILABLE → 开始/继续 3 秒确认流程
        if not self._idle_check_pending:
            self._idle_first_check = relevant
            self._idle_check_pending = True
            self._update_pipeline_label("confirming")
            QTimer.singleShot(3000, self._on_idle_check_timeout)

    def _on_idle_check_timeout(self):
        """3 秒后回调：再次检测，若与第一次一致则判定空闲。"""
        if not self._idle_check_pending:
            return

        try:
            all_status = self.status_ctrl.get_all_statuses() if self.status_ctrl else {}
        except Exception:
            all_status = {}

        relevant = {
            aid: d.get("connection")
            for aid, d in all_status.items()
            if d.get("connection") in ("AVAILABLE", "BUSY")
        }
        first_snapshot = self._idle_first_check or {}

        # 比较两次快照：关注臂集合相同且全部 AVAILABLE
        if relevant and relevant == first_snapshot:
            all_available = all(v == "AVAILABLE" for v in relevant.values())
            if all_available:
                self._pipeline_idle = True
                self._update_pipeline_label("idle")
                self._idle_check_pending = False
                return

        self._reset_idle_state()

    def _reset_idle_state(self):
        """重置空闲检测状态"""
        self._pipeline_idle = False
        self._idle_first_check = None
        self._idle_check_pending = False
        self._update_pipeline_label("running")

    def _update_pipeline_label(self, state: str = "running"):
        """更新流水线状态标签。
        state: "running" → 运行中 | "confirming" → 确认中… | "idle" → 空闲"""
        if state == "idle":
            self._pipeline_status_label.setText("流水线: 空闲")
            self._pipeline_status_label.setStyleSheet(
                "color: #389e0d; background: #f6ffed; border: 1px solid #b7eb8f; "
                "border-radius: 8px; padding: 6px 14px;"
            )
        elif state == "confirming":
            self._pipeline_status_label.setText("流水线: 确认中…")
            self._pipeline_status_label.setStyleSheet(
                "color: #d46b08; background: #fff7e6; border: 1px solid #ffd591; "
                "border-radius: 8px; padding: 6px 14px;"
            )
        else:
            self._pipeline_status_label.setText("流水线: 运行中")
            self._pipeline_status_label.setStyleSheet(
                "color: #8c8c8c; background: #fafafa; border: 1px solid #f0f0f0; "
                "border-radius: 8px; padding: 6px 14px;"
            )

    def _check_status_alerts(self):
        """检测状态变化：当机械臂从 AVAILABLE 变为故障/离线状态时弹出提示。
        BUSY 是正常工作状态，不触发告警。"""
        if not self.status_ctrl:
            return
        try:
            current = self.status_ctrl.get_all_statuses()
        except Exception:
            return

        # 需要告警的状态（不含 BUSY）
        FAULT_STATES = {"OFFLINE", "MAINTENANCE", "RECOVERY", "Stop", "STOP", "FAULT"}

        for arm_id, data in current.items():
            conn = data.get("connection", "OFFLINE")
            arm_status = data.get("arm_status", "")
            raw = arm_status.strip().upper()
            prev = self._prev_statuses.get(arm_id)
            # 刚启动时跳过（prev 为空），BUSY 不告警
            if prev is not None and prev == "AVAILABLE":
                if raw == "BUSY" or conn == "BUSY":
                    pass  # BUSY 是正常工作状态，不告警
                elif conn in FAULT_STATES or raw in FAULT_STATES or conn == "OFFLINE":
                    QTimer.singleShot(100, lambda aid=arm_id, s=arm_status:
                        QMessageBox.warning(self, "机械臂故障",
                            f"⚠ 机械臂 [{aid}] 状态异常！\n\n当前状态: {s}\n\n请前往总览页查看详情。"))
            self._prev_statuses[arm_id] = conn

        # 清理不在线的旧记录
        for arm_id in list(self._prev_statuses.keys()):
            if arm_id not in current:
                del self._prev_statuses[arm_id]

    # ── 卡片1 ──
    def _refresh_status_table(self):
        if not self.status_ctrl:
            return
        try:
            all_status = self.status_ctrl.get_all_statuses()
        except Exception:
            return
        arms = sorted(all_status.items())
        self.status_table.setRowCount(len(arms))
        for i, (arm_id, data) in enumerate(arms):
            conn = data.get("connection", "OFFLINE")
            raw = data.get("arm_status", "--").strip().lower()
            resolved = "Stop" if raw in ("stop", "stopped") else data.get("arm_status", "--")
            ni = QTableWidgetItem(arm_id); ni.setFont(self._f(13, 600)); ni.setForeground(QColor("#262626" if conn == "AVAILABLE" else "#bfbfbf"))
            self.status_table.setItem(i, 0, ni)
            self._badge_cell(i, 1, conn)
            display = "急停" if resolved == "Stop" else resolved
            self._badge_cell(i, 2, display, resolved)

    def _badge_cell(self, row, col, text, key=None):
        bg, fg = MORANDI.get(key or text, ("#f5f5f5", "#8c8c8c"))
        item = QTableWidgetItem(text); item.setFont(self._f(12, 500)); item.setForeground(QColor(fg)); item.setBackground(QColor(bg)); item.setTextAlignment(Qt.AlignCenter)
        self.status_table.setItem(row, col, item)

    # ── 卡片2: 离线机械臂 ──
    # 离线 = 非 AVAILABLE 且 非 BUSY（即 OFFLINE / MAINTENANCE / Stop / RECOVERY）
    def _refresh_stats(self):
        self._offline_list.clear()

        offline_arms = {}  # arm_id → connection status
        online_arms = set()
        states = {}
        if self.status_ctrl:
            try:
                states = self.status_ctrl.get_all_statuses()
                for aid, d in states.items():
                    conn = d.get("connection", "OFFLINE")
                    arm_status = d.get("arm_status", "")
                    raw = arm_status.strip().lower()
                    if conn == "AVAILABLE":
                        online_arms.add(aid)
                    # 不在线且非忙碌 → 视为离线/异常
                    if conn not in ("AVAILABLE", "BUSY") and raw != "busy":
                        offline_arms[aid] = conn
            except Exception:
                pass

        # 清除已恢复在线的臂的自动重分配记录
        for aid in list(self._auto_reassigned_arms):
            if aid in online_arms:
                self._auto_reassigned_arms.discard(aid)

        # 对未自动重分配的离线臂尝试自动分配
        for arm_id in sorted(offline_arms.keys()):
            if arm_id not in self._auto_reassigned_arms:
                self._auto_reassign_if_possible(arm_id)

        if not offline_arms:
            self._offline_list.setVisible(False)
            self._offline_empty.setVisible(True)
            self._offline_empty.setText("✓\n\n所有机械臂均在线上" if states else "等待设备状态")
            return

        self._offline_list.setVisible(True)
        self._offline_empty.setVisible(False)

        for arm_id, conn in sorted(offline_arms.items()):
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 52))
            self._offline_list.addItem(item)
            self._offline_list.setItemWidget(item, self._build_offline_row(arm_id, conn))

    def _auto_reassign_if_possible(self, arm_id: str):
        """自动将离线机械臂的活跃任务分配至有空闲位的其他臂。
        仅填充空闲位（<4个活跃任务），不替代已有活跃任务。
        成功后将该臂加入 _auto_reassigned_arms。"""
        try:
            data = store.read_task_file(task_path())
        except TASK_ERRORS as exc:
            logger.warning("无法读取任务，未进行重分配: %s", exc)
            return
        all_tasks = store.task_lists(data)
        arm_tasks = all_tasks.get(arm_id, [])
        pending = [i for i, task in enumerate(arm_tasks) if is_active(task)]
        if not pending:
            return

        if not self.status_ctrl:
            return
        statuses = self.status_ctrl.get_all_statuses()
        if statuses.get(arm_id, {}).get("connection") != "OFFLINE":
            return

        def arm_type(name):
            cfg = data.get(f"_config_{name}")
            model = cfg.get("types_of_robotic_arms") if isinstance(cfg, dict) else None
            return str(model or statuses.get(name, {}).get("types_of_robotic_arms") or "").strip()

        source_type = arm_type(arm_id)
        available = []
        for name, tasks in all_tasks.items():
            if name == arm_id or statuses.get(name, {}).get("connection") != "AVAILABLE":
                continue
            if source_type and arm_type(name) != source_type:
                continue
            if active_count(tasks) < MAX_ACTIVE:
                available.append(name)

        # 按位置记录实际移动的任务。旧文件中的 ID 可能缺失或重复。
        updates = {}
        moved = set()
        for i in pending:
            if not available:
                break
            target = available.pop(0)
            if target not in updates:
                updates[target] = list(all_tasks[target])
            updates[target].append(arm_tasks[i])
            moved.add(i)
            if active_count(updates[target]) < MAX_ACTIVE:
                available.append(target)

        if not moved:
            return
        updates[arm_id] = [task for i, task in enumerate(arm_tasks) if i not in moved]
        try:
            store.update_task_lists(updates, task_path(), expected=all_tasks)
        except TASK_ERRORS as exc:
            logger.warning("自动重分配未保存: %s", exc)
            return
        if len(moved) == len(pending):
            self._auto_reassigned_arms.add(arm_id)

    def _on_reassign_tasks(self, arm_id: str):
        """打开按任务重分配弹窗"""
        dlg = TaskReassignPerTaskDialog(arm_id, self)
        if dlg.exec_():
            self._auto_reassigned_arms.discard(arm_id)
            self._refresh_stats()

    def _on_adjust_auto_reassign(self, arm_id: str):
        """调整自动安排 → 打开手动重分配弹窗进行微调"""
        dlg = TaskReassignPerTaskDialog(arm_id, self)
        dlg.setWindowTitle(f"调整自动安排 — {arm_id}")
        if dlg.exec_():
            self._refresh_stats()

    # ── 卡片3: 未注册机械臂 (动态状态) ──
    def _refresh_unregistered(self):
        # 真实未注册
        online = set()
        if self.status_ctrl:
            try:
                for aid, d in self.status_ctrl.get_all_statuses().items():
                    if d.get("connection") == "AVAILABLE":
                        online.add(aid)
            except Exception:
                pass
        try:
            configured = set(read_tasks())
        except TASK_ERRORS as exc:
            logger.warning("配置读取失败，无法判断注册状态: %s", exc)
            return

        real_unreg = sorted(online - configured - self._ignored_arms)
        all_unreg_names = real_unreg

        # 清除旧列表
        while self._list_layout.count() > 1:
            w = self._list_layout.takeAt(0)
            if w.widget():
                w.widget().deleteLater()

        count = len(all_unreg_names)

        if count == 0:
            # 状态 A
            self._list_container.setVisible(False)
            self._empty_widget.setVisible(True)
            self._unreg_badge.setVisible(False)
            self._empty_widget.findChildren(QLabel)[1].setText("所有在线机械臂均已注册" if online else "暂无在线机械臂")
            return

        # 状态 B
        self._empty_widget.setVisible(False)
        self._list_container.setVisible(True)
        self._unreg_badge.setText(f"发现 {count} 个未处理设备")
        self._unreg_badge.setVisible(True)

        for name in all_unreg_names:
            row = self._build_device_row(name, "—", "—")
            self._list_layout.insertWidget(self._list_layout.count() - 1, row)

    # ══════════════════════════════════════════════════════════
    def _f(self, size, weight=400):
        f = QFont("Inter, PingFang SC, Microsoft YaHei UI", size)
        f.setWeight(weight)
        return f

    def set_arm_info_map(self, arm_info_map: dict):
        pass

    def close(self):
        self.timer.stop()
        if self.status_ctrl:
            try:
                self.status_ctrl.destroy()
            except Exception:
                pass
