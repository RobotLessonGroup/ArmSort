"""
分类统计页 — 现代卡片式
"""
import os, json, glob
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QComboBox, QMessageBox, QSplitter
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QColor
from interfaces.YOLO.labels import MODEL_LABELS

STATS_DIR = os.path.expanduser("~/.smartarm")
FILTER_ALL = "全部机械臂"

TABLE_STYLE = """
    QTableWidget { background: transparent; border: none; gridline-color: #f5f5f5; font-size: 13px; }
    QTableWidget::item { padding: 8px 10px; border-bottom: 1px solid #fafafa; }
    QHeaderView::section { background: #fafafa; color: #8c8c8c; border: none; border-bottom: 1px solid #f0f0f0; padding: 10px 10px; font-size: 12px; font-weight: 600; }
"""

CARD_STYLE = """
    QFrame#StatCard { background: #ffffff; border: 1px solid #f0f0f0; border-radius: 12px; }
"""


def _discover_arms_from_stats() -> list:
    arms = []
    for path in glob.glob(os.path.join(STATS_DIR, "class_statistics_*.json")):
        arm_id = os.path.basename(path)[len("class_statistics_"):-5]
        if arm_id.lower() != "global":
            arms.append(arm_id)
    return sorted(arms)


def _load_stats(arm_id: str) -> dict:
    path = os.path.join(STATS_DIR, f"class_statistics_{arm_id}.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return {int(k): int(v) for k, v in json.load(f).items()}
    except Exception:
        return {}


def _load_all_stats() -> dict:
    all_stats = {}
    for arm_id in _discover_arms_from_stats():
        stats = _load_stats(arm_id)
        if stats:
            all_stats[arm_id] = stats
    return all_stats


def _class_name(class_id: int) -> str:
    if 0 <= class_id < len(MODEL_LABELS):
        return MODEL_LABELS[class_id]
    return f"class_{class_id}"


class StatisticsPage(QWidget):
    """分类抓取统计"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_stats: dict = {}
        self._filter_arm: str = FILTER_ALL
        self._build_ui()
        QTimer.singleShot(300, self.refresh)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(5000)
        self._refresh_timer.timeout.connect(self.refresh)
        self._refresh_timer.start()

    # ══════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════
    def _build_ui(self):
        self.setStyleSheet("background: #f5f6f9;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # 标题
        title = QLabel("分类统计")
        title.setFont(self._f(22, 700))
        title.setStyleSheet("color: #262626; background: transparent;")
        layout.addWidget(title)

        # 描述 + 状态
        desc_row = QHBoxLayout()
        desc = QLabel(f"数据源 · {STATS_DIR}/class_statistics_*.json")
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
        toolbar.addWidget(QLabel("筛选机械臂:"))
        toolbar.itemAt(0).widget().setStyleSheet("color: #8c8c8c; font-size: 13px; background: transparent;")
        self.filter_combo = QComboBox()
        self.filter_combo.setMinimumWidth(180)
        self.filter_combo.setStyleSheet("""
            QComboBox { background: #ffffff; border: 1px solid #e8e8e8; border-radius: 8px; padding: 6px 10px; font-size: 13px; color: #262626; }
            QComboBox:focus { border-color: #1890ff; }
            QComboBox::drop-down { border: none; width: 20px; }
            QComboBox QAbstractItemView { background: #ffffff; border: 1px solid #e8e8e8; border-radius: 6px; }
        """)
        self.filter_combo.currentTextChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.filter_combo)
        toolbar.addStretch()
        self.refresh_btn = QPushButton("刷新统计")
        self.refresh_btn.setStyleSheet("""
            QPushButton { background: #1890ff; color: #ffffff; border: none; border-radius: 8px; padding: 8px 16px; font-size: 12px; font-weight: 600; }
            QPushButton:hover { background: #40a9ff; }
        """)
        self.refresh_btn.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_btn)
        layout.addLayout(toolbar)

        # 主体（可拖拽调整）
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)
        splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")

        # 左侧：统计表
        left_card, lcl = self._make_card("抓取计数")
        self.stats_table = QTableWidget(0, 4)
        self.stats_table.setHorizontalHeaderLabels(["机械臂", "类别ID", "物品名称", "抓取次数"])
        self.stats_table.setStyleSheet(TABLE_STYLE)
        self.stats_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.stats_table.verticalHeader().setVisible(False)
        self.stats_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.stats_table.setShowGrid(False)
        self.stats_table.setMinimumHeight(400)
        lcl.addWidget(self.stats_table, 1)
        splitter.addWidget(left_card)

        # 右侧：汇总 + TOP 5（垂直可拖拽）
        v_splitter = QSplitter(Qt.Vertical)
        v_splitter.setHandleWidth(6)
        v_splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")

        sum_card, scl = self._make_card("统计汇总")
        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setFont(self._f(13))
        self.summary_label.setStyleSheet("color: #334155; background: transparent; padding: 8px;")
        scl.addWidget(self.summary_label, 1)
        v_splitter.addWidget(sum_card)

        top_card, tcl = self._make_card("TOP 5")
        self.top_label = QLabel("")
        self.top_label.setWordWrap(True)
        self.top_label.setFont(self._f(12))
        self.top_label.setStyleSheet("color: #334155; background: transparent; padding: 8px;")
        tcl.addWidget(self.top_label, 1)
        v_splitter.addWidget(top_card)
        v_splitter.setSizes([200, 200])

        splitter.addWidget(v_splitter)
        splitter.setSizes([600, 300])
        layout.addWidget(splitter, 1)

    def _make_card(self, title_text: str) -> tuple:
        card = QFrame()
        card.setObjectName("StatCard")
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
    # 数据
    # ══════════════════════════════════════════════════════════
    def refresh(self):
        self._all_stats = _load_all_stats()
        arms = sorted(self._all_stats.keys())
        current = self.filter_combo.currentText()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem(FILTER_ALL)
        if arms:
            self.filter_combo.addItems(arms)
        if current and (current == FILTER_ALL or current in arms):
            self.filter_combo.setCurrentText(current)
        self.filter_combo.blockSignals(False)
        self._filter_arm = self.filter_combo.currentText()
        self._populate_table()

    def _filtered_rows(self) -> list:
        rows = []
        if self._filter_arm == FILTER_ALL:
            for arm_id, stats in self._all_stats.items():
                for cid, count in stats.items():
                    rows.append((arm_id, cid, count))
            rows.sort(key=lambda r: (r[0], r[1]))
        else:
            stats = self._all_stats.get(self._filter_arm, {})
            for cid, count in stats.items():
                rows.append((self._filter_arm, cid, count))
            rows.sort(key=lambda r: r[1])
        return rows

    def _populate_table(self):
        rows = self._filtered_rows()
        has_data = len(rows) > 0
        self.stats_table.setRowCount(len(rows))
        for i, (arm_id, cid, count) in enumerate(rows):
            self.stats_table.setItem(i, 0, QTableWidgetItem(arm_id))
            self.stats_table.setItem(i, 1, QTableWidgetItem(str(cid)))
            self.stats_table.setItem(i, 2, QTableWidgetItem(_class_name(cid)))
            ci = QTableWidgetItem(str(count))
            ci.setTextAlignment(Qt.AlignCenter)
            self.stats_table.setItem(i, 3, ci)
        self.stats_table.setColumnHidden(0, self._filter_arm != FILTER_ALL)

        # 汇总
        total = sum(c for _, _, c in rows)
        classes = len(set(cid for _, cid, _ in rows))
        arm_count = len(set(a for a, _, _ in rows)) if self._filter_arm == FILTER_ALL else 1
        arm_desc = f"{arm_count} 台机械臂" if self._filter_arm == FILTER_ALL else self._filter_arm

        self.summary_label.setText(f"数据来源: {arm_desc}\n总抓取次数: {total}\n物品种类数: {classes}")

        # TOP 5
        merged: dict = {}
        for _, cid, count in rows:
            merged[cid] = merged.get(cid, 0) + count
        top5 = sorted(merged.items(), key=lambda x: -x[1])[:5]
        lines = [f"{r}. {_class_name(cid)} (ID:{cid}) — {count} 次" for r, (cid, count) in enumerate(top5, 1)]
        self.top_label.setText("\n".join(lines) if lines else "暂无数据")

        if self._filter_arm != FILTER_ALL:
            path = os.path.join(STATS_DIR, f"class_statistics_{self._filter_arm}.json")
            if os.path.exists(path):
                from datetime import datetime
                ts = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%H:%M:%S")
                self.file_status.setText(f"● {self._filter_arm} · 更新: {ts}")
                self.file_status.setStyleSheet("color: #52c41a;")

    def _on_filter_changed(self, name: str):
        self._filter_arm = name
        self._populate_table()

    def set_refresh_interval(self, seconds: int):
        self._refresh_timer.setInterval(seconds * 1000)

    def set_arm_list(self, arm_list: list):
        self.refresh()

    # ══════════════════════════════════════════════════════════
    def _f(self, size, weight=400):
        f = QFont("Inter, PingFang SC, Microsoft YaHei UI", size)
        f.setWeight(weight)
        return f

    def close(self):
        self._refresh_timer.stop()
