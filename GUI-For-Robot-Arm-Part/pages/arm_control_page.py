"""
机械臂状态页
- 显示当前状态、当前任务、设备信息
- 支持手动状态切换: 可用 / 离线 / 检修 / 故障
"""
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QGridLayout, QScrollArea
)
from PyQt5.QtCore import Qt

from widgets.arm_panel import ArmPanel


class ArmControlPage(QWidget):
    """机械臂状态：显示 + 手动状态切换"""

    def __init__(self, status_manager=None, task_simulator=None, parent=None, arm_bridge=None):
        super().__init__(parent)
        self.sm = status_manager
        self.task_sim = task_simulator
        self.arm_bridge = arm_bridge
        self.panels: dict = {}
        self.arm_list: list = []
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("机械臂状态")
        title.setObjectName("PageHeader")
        desc = QLabel(
            "状态显示与手动切换 · 可用 / 离线 / 检修 / 故障 · "
            "通过 /{arm_id}/arm_status_control 话题下发状态指令"
        )
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.panels_container = QWidget()
        self.panels_layout = QGridLayout(self.panels_container)
        self.panels_layout.setContentsMargins(24, 4, 24, 8)
        self.panels_layout.setSpacing(16)
        scroll.setWidget(self.panels_container)
        layout.addWidget(scroll, 1)

    def set_arm_list(self, arm_list: list):
        """刷新机械臂列表: [(arm_id, arm_info), ...]"""
        self.arm_list = arm_list
        for panel in self.panels.values():
            panel.close()
            panel.setParent(None)
            panel.deleteLater()
        self.panels.clear()
        for i, (arm_id, info) in enumerate(arm_list):
            panel = ArmPanel(arm_id, info, self.sm, self.task_sim,
                             arm_bridge=self.arm_bridge)
            self.panels[arm_id] = panel
            self.panels_layout.addWidget(panel, i, 0)
        for panel in self.panels.values():
            panel.refresh_status()

    def close(self):
        for panel in self.panels.values():
            panel.close()
