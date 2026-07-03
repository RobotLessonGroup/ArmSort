"""
实时监控页 - 调用 GlobalStatusController + get_latest_frame
- 上半部分：状态卡片网格（每台机械臂一张）
- 下半部分：视频流 + OSD 信息
"""
import time
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGridLayout, QFrame,
    QComboBox, QPushButton
)
from PyQt5.QtCore import Qt, QTimer

# 调用 SDK 接口
from ...Communication.status_controller import GlobalStatusController
from ...Communication.image_controller import get_latest_frame
from ..widgets.status_card import StatusCard
from ..widgets.video_widget import VideoWidget


class MonitorPage(QWidget):
    """实时监控：状态卡片 + 视频流"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.status_ctrl = None
        self.status_cards: dict = {}  # arm_id -> StatusCard
        self.current_arm: str = ""
        self._init_status_ctrl()
        self._build_ui()
        self._start_timers()

    def _init_status_ctrl(self):
        """调用 GlobalStatusController 订阅全局状态"""
        try:
            self.status_ctrl = GlobalStatusController()
            self._ros_ok = True
        except Exception as e:
            print(f"[MonitorPage] 状态控制器初始化失败: {e}")
            self.status_ctrl = None
            self._ros_ok = False

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题
        title = QLabel("实时监控")
        title.setObjectName("PageHeader")
        desc = QLabel("订阅 /global_arm_status · 实时显示各机械臂状态与视频流")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        # ---- 状态卡片网格 ----
        cards_label = QLabel("▶ 机械臂状态")
        cards_label.setStyleSheet(
            "color: #00d9ff; font-weight: 600; padding: 8px 24px; font-size: 13px;"
        )
        layout.addWidget(cards_label)
        self.cards_container = QWidget()
        self.cards_layout = QGridLayout(self.cards_container)
        self.cards_layout.setContentsMargins(24, 4, 24, 8)
        self.cards_layout.setSpacing(12)
        layout.addWidget(self.cards_container)

        # ---- 视频区 ----
        video_label = QLabel("▶ 实时视频流")
        video_label.setStyleSheet(
            "color: #00d9ff; font-weight: 600; padding: 8px 24px 4px 24px; font-size: 13px;"
        )
        layout.addWidget(video_label)

        video_bar = QHBoxLayout()
        video_bar.setContentsMargins(24, 0, 24, 4)
        video_bar.addWidget(QLabel("机械臂:"))
        self.video_arm_combo = QComboBox()
        self.video_arm_combo.setMinimumWidth(180)
        self.video_arm_combo.currentTextChanged.connect(self._on_arm_changed)
        video_bar.addWidget(self.video_arm_combo)
        video_bar.addStretch()
        layout.addLayout(video_bar)

        video_container = QFrame()
        video_container.setObjectName("VideoFrame")
        video_container.setMinimumHeight(360)
        vc_layout = QVBoxLayout(video_container)
        vc_layout.setContentsMargins(0, 0, 0, 0)
        self.video_widget = VideoWidget("Monitor")
        vc_layout.addWidget(self.video_widget)
        layout.addWidget(video_container, 1)

    def _start_timers(self):
        # 状态刷新 1Hz
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(1000)
        self.status_timer.timeout.connect(self._refresh_status)
        self.status_timer.start()
        # 视频流刷新 ~30Hz
        self.video_timer = QTimer(self)
        self.video_timer.setInterval(33)
        self.video_timer.timeout.connect(self._refresh_video)
        self.video_timer.start()

    def set_arm_list(self, arm_list: list):
        """外部刷新可用机械臂列表"""
        current = self.video_arm_combo.currentText()
        self.video_arm_combo.blockSignals(True)
        self.video_arm_combo.clear()
        self.video_arm_combo.addItems(arm_list if arm_list else ["(暂无)"])
        if current and current in arm_list:
            self.video_arm_combo.setCurrentText(current)
        self.video_arm_combo.blockSignals(False)
        self.current_arm = self.video_arm_combo.currentText()

    def _on_arm_changed(self, name: str):
        self.current_arm = name

    def _refresh_status(self):
        """从 GlobalStatusController 拉取最新状态"""
        if not self.status_ctrl:
            return
        try:
            statuses = self.status_ctrl.get_all_statuses()
        except Exception:
            return

        # 同步卡片
        for arm_id, card in list(self.status_cards.items()):
            if arm_id not in statuses:
                card.setVisible(False)
        # 新建/更新卡片
        for i, (arm_id, st) in enumerate(statuses.items()):
            if arm_id not in self.status_cards:
                card = StatusCard(arm_id)
                self.status_cards[arm_id] = card
                self.cards_layout.addWidget(card, i // 4, i % 4)
            self.status_cards[arm_id].update_status(st)
            self.status_cards[arm_id].setVisible(True)

    def _refresh_video(self):
        """调用 get_latest_frame 拉取最新帧"""
        if not self.current_arm or self.current_arm == "(暂无)":
            return
        try:
            frame = get_latest_frame(self.current_arm)
        except Exception:
            frame = None
        if frame is not None:
            # OSD 叠加
            online = ""
            if self.status_ctrl:
                st = self.status_ctrl.get_arm_status(self.current_arm)
                online = st.get("connection", "-")
            self.video_widget.set_frame(
                frame,
                osd={
                    "Arm": self.current_arm,
                    "Conn": online,
                    "FPS": f"{self.video_widget._fps:.1f}",
                }
            )
        else:
            self.video_widget.set_placeholder(f"等待 {self.current_arm} 视频流...")

    def close(self):
        """清理资源"""
        self.status_timer.stop()
        self.video_timer.stop()
        if self.status_ctrl:
            try:
                self.status_ctrl.destroy()
            except Exception:
                pass
