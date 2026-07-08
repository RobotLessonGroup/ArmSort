"""
设备总览页
- 调用 SystemConfig.arm_info.get_arm_info 获取本机配置
- 调用 StatusManager.get_status 轮询机械臂状态
- 以大号状态面板展示本机机械臂的完整状态（替代原来过小的状态卡片）
"""
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea
)
from PyQt5.QtCore import Qt, QTimer

from ..widgets.arm_panel import ArmPanel
from .. import state as gui_state


class OverviewPage(QWidget):
    """设备总览：本机配置信息 + 大号机械臂状态面板"""

    def __init__(self, status_manager=None, task_simulator=None, parent=None):
        super().__init__(parent)
        self.sm = status_manager
        self.task_sim = task_simulator
        self.arm_list: list = []          # [(arm_id, arm_info_dict), ...]
        self.status_panel: ArmPanel = None
        self._build_ui()
        self._start_timer()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("设备总览")
        title.setObjectName("PageHeader")
        desc = QLabel("调用 get_arm_info 读取本机配置 · 调用 StatusManager.get_status 轮询本机机械臂状态")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        # ---- 本机配置信息 ----
        self.local_info_label = QLabel("正在读取本机配置...")
        self.local_info_label.setObjectName("MetricVal")
        layout.addWidget(self.local_info_label)

        # ---- 大号状态面板区 ----
        section_label = QLabel("▶ 本机机械臂状态")
        section_label.setObjectName("SectionLabel")
        layout.addWidget(section_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.panel_container = QWidget()
        self.panel_layout = QVBoxLayout(self.panel_container)
        self.panel_layout.setContentsMargins(24, 4, 24, 12)
        self.panel_layout.setSpacing(12)
        scroll.setWidget(self.panel_container)
        layout.addWidget(scroll, 1)

    def _start_timer(self):
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self._refresh_status)
        self.timer.start()

    def set_arm_list(self, arm_list: list):
        """外部刷新机械臂列表: [(arm_id, arm_info), ...]（Robot Part 仅一台）"""
        # 清理旧面板
        if self.status_panel is not None:
            self.status_panel.close()
            self.status_panel.setParent(None)
            self.status_panel.deleteLater()
            self.status_panel = None

        self.arm_list = arm_list
        if not arm_list:
            empty = QLabel("未检测到本机机械臂")
            empty.setObjectName("MetricKey")
            empty.setAlignment(Qt.AlignCenter)
            self.panel_layout.addWidget(empty)
            return

        # 创建大号状态面板
        arm_id, info = arm_list[0]
        self.status_panel = ArmPanel(
            arm_id, info, self.sm, self.task_sim, large_mode=True
        )
        self.panel_layout.addWidget(self.status_panel)
        # 立即刷新一次
        self.status_panel.refresh_status()

    def set_local_info(self, info_text: str):
        self.local_info_label.setText(info_text)

    def _refresh_status(self):
        """轮询 StatusManager.get_status 刷新状态面板"""
        if not self.sm or not self.arm_list:
            return
        arm_id, info = self.arm_list[0]
        try:
            status = self.sm.get_status(arm_id, timeout_sec=0.3) or "OFFLINE"
        except Exception:
            status = "OFFLINE"
        # 合并 GUI 层故障标记
        if gui_state.get_fault(arm_id):
            status = "FAULT"
        if self.status_panel is not None:
            # 如果面板当前显示状态与后端不一致，同步刷新
            self.status_panel._apply_displayed_status(status)

    def refresh_local_info(self):
        """调用 get_arm_info 读取本机配置并显示"""
        try:
            from SystemConfig.arm_info import get_arm_info
            data = get_arm_info()
            normal = data.get("normal", {}) if isinstance(data, dict) else {}
            mqtt = data.get("mqtt", {}) if isinstance(data, dict) else {}
            name = normal.get("name", "--")
            sn = normal.get("serial_no", "--")
            date = normal.get("production_date", "--")
            tp = normal.get("types_of_robotic_arms", "--")
            ip = mqtt.get("ip", "--")
            port = mqtt.get("port", "--")
            self.local_info_label.setText(
                f"本机机械臂: {name}  |  序列号: {sn}  |  类型: {tp}  |  "
                f"出厂: {date}  |  MQTT: {ip}:{port}"
            )
        except Exception as e:
            self.local_info_label.setText(f"本机配置读取失败: {e}")

    def close(self):
        self.timer.stop()
        if self.status_panel is not None:
            self.status_panel.close()
