"""
机械臂控制页
- 为每台机械臂提供独立控制界面 (ArmPanel)
- 显示当前状态、当前任务、执行进度
- 支持模拟进入检修、故障、离线及恢复运行
- 调用 StatusManager.change_status / get_status
"""
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QGridLayout, QScrollArea
)
from PyQt5.QtCore import Qt

from ..widgets.arm_panel import ArmPanel


class ArmControlPage(QWidget):
    """机械臂独立控制：每台机械臂一个 ArmPanel"""

    def __init__(self, status_manager=None, task_simulator=None, parent=None):
        super().__init__(parent)
        self.sm = status_manager
        self.task_sim = task_simulator
        self.panels: dict = {}   # arm_id -> ArmPanel
        self.arm_list: list = []
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("机械臂控制")
        title.setObjectName("PageHeader")
        desc = QLabel(
            "每台机械臂独立控制面板 · 显示状态/任务/进度 · "
            "调用 StatusManager.change_status / get_status（/&#123;arm_id&#125;/arm_status_control 话题 + /&#123;arm_id&#125;/get_arm_status 服务）"
        )
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        # 提示
        hint = QLabel("▶ 可对每台机械臂独立模拟：恢复运行 / 离线 / 检修 / 故障 / 恢复")
        hint.setObjectName("SectionLabel")
        layout.addWidget(hint)

        # 滚动区域承载多个 ArmPanel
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
        # 清空旧面板
        for panel in self.panels.values():
            panel.close()
            panel.setParent(None)
            panel.deleteLater()
        self.panels.clear()
        # 新建面板
        for i, (arm_id, info) in enumerate(arm_list):
            panel = ArmPanel(arm_id, info, self.sm, self.task_sim)
            self.panels[arm_id] = panel
            # 单列布局，每行一台机械臂
            self.panels_layout.addWidget(panel, i, 0)
        # 初始刷新一次状态
        for panel in self.panels.values():
            panel.refresh_status()

    def close(self):
        for panel in self.panels.values():
            panel.close()
