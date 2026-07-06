"""
分类统计页

参考 MainPart planning_statistics_node.py:
  - 数据源: ~/.smartarm/class_statistics_{arm_id}.json
  - ROS Topic: /{arm_id}/class_statistics_summary (实时推送 JSON)
  - Service: /{arm_id}/add_class_count (AddClassCount)

默认展示全部机械臂的汇总统计，用户可通过下拉筛选单台机械臂。
"""
import os
import json
import glob
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QGroupBox,
    QComboBox, QMessageBox
)
from PyQt5.QtCore import Qt, QTimer

from interfaces.YOLO.labels import MODEL_LABELS

# 参考 MainPart planning_statistics_node.py: db_dir
STATS_DIR = os.path.expanduser("~/.smartarm")
FILTER_ALL = "全部机械臂"


def _discover_arms_from_stats() -> list:
    """扫描 class_statistics_*.json 发现所有有统计数据的机械臂"""
    arms = []
    pattern = os.path.join(STATS_DIR, "class_statistics_*.json")
    for path in glob.glob(pattern):
        basename = os.path.basename(path)
        arm_id = basename[len("class_statistics_"):-len(".json")]
        if arm_id.lower() == "global":
            continue
        arms.append(arm_id)
    return sorted(arms)


def _load_stats(arm_id: str) -> dict:
    """读取本地统计 JSON → {class_id: count}"""
    path = os.path.join(STATS_DIR, f"class_statistics_{arm_id}.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return {int(k): int(v) for k, v in data.items()}
    except Exception:
        return {}


def _load_all_stats() -> dict:
    """读取全部机械臂的统计 → {arm_id: {class_id: count}}"""
    all_stats = {}
    for arm_id in _discover_arms_from_stats():
        stats = _load_stats(arm_id)
        if stats:
            all_stats[arm_id] = stats
    return all_stats


def _class_name(class_id: int) -> str:
    """YOLO 标签 class_id → 名称"""
    if 0 <= class_id < len(MODEL_LABELS):
        return MODEL_LABELS[class_id]
    return f"class_{class_id}"


class StatisticsPage(QWidget):
    """分类抓取统计 — 默认全览，可筛选"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_stats: dict = {}     # {arm_id: {class_id: count}}
        self._filter_arm: str = FILTER_ALL
        self._build_ui()
        QTimer.singleShot(300, self.refresh)
        # 每 5 秒自动刷新
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(5000)
        self._refresh_timer.timeout.connect(self.refresh)
        self._refresh_timer.start()

    # ================================================================
    # UI
    # ================================================================
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("分类统计")
        title.setObjectName("PageHeader")
        layout.addWidget(title)

        desc_layout = QHBoxLayout()
        desc_layout.setContentsMargins(24, 4, 24, 4)
        desc = QLabel(
            f"数据源 · {STATS_DIR}/class_statistics_*.json  "
            "（参考 MainPart planning_statistics_node.py）"
        )
        desc.setObjectName("PageDesc")
        desc_layout.addWidget(desc)
        desc_layout.addStretch()
        self.file_status = QLabel("")
        desc_layout.addWidget(self.file_status)
        layout.addLayout(desc_layout)

        # ---- 工具栏 ----
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(24, 8, 24, 8)

        toolbar.addWidget(QLabel("筛选机械臂:"))
        self.filter_combo = QComboBox()
        self.filter_combo.setMinimumWidth(180)
        self.filter_combo.currentTextChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.filter_combo)

        toolbar.addStretch()

        self.refresh_btn = QPushButton("刷新统计")
        self.refresh_btn.setObjectName("PrimaryBtn")
        self.refresh_btn.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_btn)

        layout.addLayout(toolbar)

        # ---- 主体 ----
        body = QHBoxLayout()
        body.setContentsMargins(24, 8, 24, 8)
        body.setSpacing(16)

        # 左侧：统计表
        left = QVBoxLayout()
        table_label = QLabel("抓取计数")
        table_label.setStyleSheet(
            "color: #00d9ff; font-weight: 600; padding: 4px 0;"
        )
        left.addWidget(table_label)

        self.stats_table = QTableWidget(0, 4)
        self.stats_table.setHorizontalHeaderLabels(
            ["机械臂", "类别ID", "物品名称", "抓取次数"]
        )
        self.stats_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.stats_table.verticalHeader().setVisible(False)
        self.stats_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.stats_table.setAlternatingRowColors(True)
        self.stats_table.setMinimumHeight(400)
        left.addWidget(self.stats_table, 1)

        body.addLayout(left, 3)

        # 右侧：汇总
        right = QVBoxLayout()

        summary_group = QGroupBox("统计汇总")
        sv = QVBoxLayout(summary_group)
        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet("font-size: 13px; padding: 8px;")
        sv.addWidget(self.summary_label)
        right.addWidget(summary_group)

        top_group = QGroupBox("TOP 5")
        tv = QVBoxLayout(top_group)
        self.top_label = QLabel("")
        self.top_label.setWordWrap(True)
        self.top_label.setStyleSheet("font-size: 13px; padding: 8px;")
        tv.addWidget(self.top_label)
        right.addWidget(top_group)

        right.addStretch()
        body.addLayout(right, 1)

        layout.addLayout(body, 1)

        # 空态
        self.empty_label = QLabel(
            "未发现统计数据\n等待机械臂完成抓取任务后自动生成"
        )
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet(
            "color: #6c7086; font-size: 14px; padding: 40px;"
        )
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

    # ================================================================
    # 数据
    # ================================================================
    def refresh(self):
        """加载全部统计 JSON，刷新下拉和表格"""
        self._all_stats = _load_all_stats()

        # 筛选下拉：全部 + 各臂
        arms = sorted(self._all_stats.keys())
        current = self.filter_combo.currentText()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem(FILTER_ALL)
        if arms:
            self.filter_combo.addItems(arms)
        if current and (current == FILTER_ALL or current in arms):
            self.filter_combo.setCurrentText(current)
        else:
            self.filter_combo.setCurrentText(FILTER_ALL)
        self.filter_combo.blockSignals(False)

        self._filter_arm = self.filter_combo.currentText()
        self._populate_table()

    def _filtered_rows(self) -> list:
        """
        返回筛选后的行列表，每行 (arm_id, class_id, count)。
        筛选为"全部"时合并所有臂数据。
        """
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
        self.stats_table.setVisible(has_data)
        self.empty_label.setVisible(not has_data)

        self.stats_table.setRowCount(len(rows))
        for i, (arm_id, cid, count) in enumerate(rows):
            self.stats_table.setItem(i, 0, QTableWidgetItem(arm_id))
            self.stats_table.setItem(i, 1, QTableWidgetItem(str(cid)))
            self.stats_table.setItem(i, 2, QTableWidgetItem(_class_name(cid)))
            count_item = QTableWidgetItem(str(count))
            count_item.setTextAlignment(Qt.AlignCenter)
            self.stats_table.setItem(i, 3, count_item)

        # 隐藏机械臂列（当筛选单台时）
        hide_arm_col = self._filter_arm != FILTER_ALL
        self.stats_table.setColumnHidden(0, hide_arm_col)

        # 汇总
        total = sum(c for _, _, c in rows)
        classes = len(set(cid for _, cid, _ in rows))
        arm_count = len(set(a for a, _, _ in rows)) if self._filter_arm == FILTER_ALL else 1

        if self._filter_arm == FILTER_ALL:
            arm_desc = f"{arm_count} 台机械臂"
        else:
            path = os.path.join(STATS_DIR, f"class_statistics_{self._filter_arm}.json")
            if os.path.exists(path):
                from datetime import datetime
                ts = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%H:%M:%S")
                self.file_status.setText(f"● {self._filter_arm} · 更新: {ts}")
                self.file_status.setStyleSheet("color: #a6e3a1;")
            arm_desc = self._filter_arm

        self.summary_label.setText(
            f"数据来源: {arm_desc}\n"
            f"总抓取次数: {total}\n"
            f"物品种类数: {classes}"
        )

        # TOP 5（merged by class_id across all visible arms）
        merged: dict = {}
        for _, cid, count in rows:
            merged[cid] = merged.get(cid, 0) + count
        top5 = sorted(merged.items(), key=lambda x: -x[1])[:5]
        lines = []
        for rank, (cid, count) in enumerate(top5, 1):
            name = _class_name(cid)
            bar = "█" * min(count, 25)
            lines.append(f"{rank}. {name} (ID:{cid}) — {count} 次\n   {bar}")
        self.top_label.setText("\n".join(lines) if lines else "暂无数据")

    def _on_filter_changed(self, name: str):
        self._filter_arm = name
        self._populate_table()

    # ================================================================
    # 外部接口
    # ================================================================
    def set_refresh_interval(self, seconds: int):
        """供主窗口调用：动态修改刷新间隔"""
        self._refresh_timer.setInterval(seconds * 1000)

    def set_arm_list(self, arm_list: list):
        self.refresh()

    def close(self):
        self._refresh_timer.stop()
