"""
总览页 — 摄像机画面 + 机械臂状态选择
布局: 摄像机画面 | 状态列表（可选择切换）
"""
import json
from collections import deque

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QPushButton, QSizePolicy
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QPixmap

VIDEO_CARD_STYLE = """
    QFrame#VideoCard {
        background: #1a1a2e;
        border: 1px solid #f0f0f0;
        border-radius: 12px;
    }
"""

STATUS_CARD_STYLE = """
    QFrame#StatusCard {
        background: #ffffff;
        border: 1px solid #f0f0f0;
        border-radius: 12px;
    }
"""

# 状态选项列表（与 ArmPanel 一致）
STATUS_OPTIONS = [
    ("1", "可用",    "#52c41a", "#f6ffed"),
    ("2", "离线",    "#8c8c8c", "#f5f5f5"),
    ("3", "检修",    "#fa8c16", "#fff7e6"),
    ("Stop", "故障", "#f5222d", "#fff1f0"),
]


class OverviewPage(QWidget):

    def __init__(self, status_manager=None, task_simulator=None, parent=None, arm_bridge=None):
        super().__init__(parent)
        self.sm = status_manager
        self.task_sim = task_simulator
        self.arm_bridge = arm_bridge
        self.arm_list: list = []
        self._current_arm_id: str = ""
        self._current_status: str = "OFFLINE"

        # 摄像机画面
        self._video_frames = deque(maxlen=1)

        self._build_ui()
        self._start_timer()
        self._hook_bridge_callbacks()
        QTimer.singleShot(200, self._refresh)

    def _hook_bridge_callbacks(self):
        if self.arm_bridge is None:
            return

        self._orig_on_video = self.arm_bridge.on_video_frame

        def on_video(arm_id: str, jpeg_bytes: bytes):
            if self._orig_on_video:
                self._orig_on_video(arm_id, jpeg_bytes)
            self._video_frames.append((arm_id, jpeg_bytes))

        self.arm_bridge.on_video_frame = on_video

    # ══════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════
    def _build_ui(self):
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        layout = QHBoxLayout()
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # 左侧: 摄像机画面
        layout.addWidget(self._build_video_card(), 3)

        # 右侧: 状态选择卡片
        layout.addWidget(self._build_status_card(), 2)

        outer_layout.addLayout(layout)

    def _build_video_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("VideoCard")
        card.setStyleSheet(VIDEO_CARD_STYLE)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(4, 4, 4, 4)
        cl.setSpacing(0)

        self._video_label = QLabel()
        self._video_label.setAlignment(Qt.AlignCenter)
        self._video_label.setMinimumSize(400, 300)
        self._video_label.setStyleSheet(
            "QLabel { background: #0d0d1a; color: #555; border-radius: 10px; font-size: 14px; }"
        )
        self._video_label.setText("等待摄像机画面...")
        cl.addWidget(self._video_label, 1)

        return card

    def _build_status_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("StatusCard")
        card.setStyleSheet(STATUS_CARD_STYLE)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        # 标题
        header = QHBoxLayout()
        title = QLabel("机械臂状态")
        title.setFont(self._f(16, 700))
        title.setStyleSheet("color: #262626; background: transparent; border: none;")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # 分隔线
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("background: #f0f0f0; max-height: 1px; border: none;")
        layout.addWidget(sep)

        # 当前机械臂信息
        self._arm_name_label = QLabel("—")
        self._arm_name_label.setFont(self._f(18, 700))
        self._arm_name_label.setStyleSheet("color: #262626; background: transparent;")
        layout.addWidget(self._arm_name_label)

        info_row = QHBoxLayout()
        info_row.setSpacing(16)
        self._arm_sn_label = QLabel("序列号: —")
        self._arm_sn_label.setFont(self._f(12))
        self._arm_sn_label.setStyleSheet("color: #8c8c8c; background: transparent;")
        info_row.addWidget(self._arm_sn_label)
        self._arm_type_label = QLabel("类型: —")
        self._arm_type_label.setFont(self._f(12))
        self._arm_type_label.setStyleSheet("color: #8c8c8c; background: transparent;")
        info_row.addWidget(self._arm_type_label)
        info_row.addStretch()
        layout.addLayout(info_row)

        # 当前状态 + 任务
        status_info_row = QHBoxLayout()
        status_info_row.setSpacing(12)
        status_info_row.addWidget(QLabel("当前状态:"))
        self._current_status_label = QLabel("OFFLINE")
        self._current_status_label.setFont(self._f(13, 600))
        self._current_status_label.setStyleSheet(
            "background: #f5f5f5; color: #8c8c8c; border-radius: 4px; padding: 4px 12px;"
        )
        status_info_row.addWidget(self._current_status_label)
        status_info_row.addWidget(QLabel("当前任务:"))
        self._current_task_label = QLabel("无")
        self._current_task_label.setFont(self._f(13, 600))
        self._current_task_label.setStyleSheet("color: #595959; background: transparent;")
        status_info_row.addWidget(self._current_task_label)
        status_info_row.addStretch()
        layout.addLayout(status_info_row)

        # 分隔
        sep2 = QFrame()
        sep2.setFrameShape(QFrame.HLine)
        sep2.setStyleSheet("background: #f0f0f0; max-height: 1px; border: none;")
        layout.addWidget(sep2)

        # 状态切换提示
        hint = QLabel("── 状态切换 ──")
        hint.setFont(self._f(12))
        hint.setStyleSheet("color: #8c8c8c; background: transparent;")
        hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(hint)

        # 状态选项列表
        self._status_buttons = []
        for code, label, fg, bg in STATUS_OPTIONS:
            btn = QPushButton(label)
            btn.setMinimumHeight(40)
            btn.setFont(self._f(13, 600))
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: {bg};
                    color: {fg};
                    border: 1px solid #e8e8e8;
                    border-radius: 8px;
                    padding: 8px 16px;
                    text-align: left;
                }}
                QPushButton:hover {{
                    border-color: {fg};
                    background: {bg};
                }}
            """)
            btn.clicked.connect(lambda checked, c=code: self._change_status(c))
            self._status_buttons.append(btn)
            layout.addWidget(btn)

        layout.addStretch()
        return card

    # ══════════════════════════════════════════════════════════
    # 状态切换
    # ══════════════════════════════════════════════════════════
    def _change_status(self, code: str):
        if not self.sm or not self._current_arm_id:
            return
        try:
            self.sm.change_status(self._current_arm_id, code)
            # 立即刷新显示
            QTimer.singleShot(300, self._refresh)
        except Exception as e:
            print(f"[OverviewPage] change_status error: {e}")

    # ══════════════════════════════════════════════════════════
    # 定时刷新
    # ══════════════════════════════════════════════════════════
    def _start_timer(self):
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._refresh)
        self.timer.start()

        self._video_timer = QTimer(self)
        self._video_timer.setInterval(50)
        self._video_timer.timeout.connect(self._refresh_video)

    def _refresh(self):
        self._refresh_status()

    def showEvent(self, event):
        super().showEvent(event)
        if self.arm_bridge:
            self.arm_bridge.set_video_enabled(True)
        self._video_timer.start()

    def hideEvent(self, event):
        self._video_timer.stop()
        if self.arm_bridge:
            self.arm_bridge.set_video_enabled(False)
        self._video_frames.clear()
        super().hideEvent(event)

    def _refresh_video(self):
        if self.isVisible() and self._video_frames:
            arm_id, jpeg = self._video_frames.pop()
            if arm_id != self._current_arm_id:
                return
            try:
                pixmap = QPixmap()
                pixmap.loadFromData(bytes(jpeg))
                if not pixmap.isNull():
                    scaled = pixmap.scaled(
                        self._video_label.width(), self._video_label.height(),
                        Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )
                    self._video_label.setPixmap(scaled)
            except Exception:
                pass

    def _refresh_status(self):
        """刷新机械臂信息与当前状态"""
        if not self.arm_list:
            return

        # 取列表中的第一台
        arm_id, info = self.arm_list[0]
        self._current_arm_id = arm_id

        # 名称
        self._arm_name_label.setText(arm_id)

        # 序列号 & 类型
        sn = info.get("serial_no", info.get("serial_number", "--"))
        tp = info.get("type", info.get("types_of_robotic_arms", "--"))
        self._arm_sn_label.setText(f"序列号: {sn}")
        self._arm_type_label.setText(f"类型: {tp}")

        # 状态 — 从 StatusManager 查询
        status = "OFFLINE"
        if self.sm:
            try:
                s = self.sm.get_status(arm_id, timeout_sec=0.3)
                if s:
                    status = s
            except Exception:
                pass
        self._current_status = status

        # 更新当前状态标签
        display = "FAULT" if status == "Stop" else status
        status_colors = {
            "AVAILABLE": ("#52c41a", "#f6ffed"),
            "ONLINE":    ("#52c41a", "#f6ffed"),
            "OFFLINE":   ("#8c8c8c", "#f5f5f5"),
            "MAINTENANCE": ("#fa8c16", "#fff7e6"),
            "RECOVERY":  ("#1890ff", "#e6f7ff"),
            "BUSY":      ("#722ed1", "#f9f0ff"),
            "Stop":      ("#f5222d", "#fff1f0"),
            "FAULT":     ("#f5222d", "#fff1f0"),
        }
        fg, bg = status_colors.get(status, ("#8c8c8c", "#f5f5f5"))
        self._current_status_label.setText(display)
        self._current_status_label.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 4px; padding: 4px 12px; font-weight: 600;"
        )

        # 当前任务
        task = "分拣物品" if status == "BUSY" else "无"
        self._current_task_label.setText(task)

    # ══════════════════════════════════════════════════════════
    # 外部接口
    # ══════════════════════════════════════════════════════════
    def set_arm_list(self, arm_list: list):
        self.arm_list = arm_list

    def set_local_info(self, info_text: str):
        pass

    def refresh_local_info(self):
        pass

    def close(self):
        self.timer.stop()
        self._video_timer.stop()

    def _f(self, size, weight=400):
        f = QFont("Inter, PingFang SC, Microsoft YaHei UI", size)
        f.setWeight(weight)
        return f
