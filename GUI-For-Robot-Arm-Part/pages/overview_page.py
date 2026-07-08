"""
设备总览页
- 显示设备总览标题
"""
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QLabel
)


class OverviewPage(QWidget):
    """设备总览"""

    def __init__(self, status_manager=None, task_simulator=None, parent=None, arm_bridge=None):
        super().__init__(parent)
        self.sm = status_manager
        self.task_sim = task_simulator
        self.arm_bridge = arm_bridge
        self.arm_list: list = []
        self.status_panel = None
        self._build_ui()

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

        layout.addStretch()

    def set_arm_list(self, arm_list: list):
        self.arm_list = arm_list

    def set_local_info(self, info_text: str):
        pass

    def refresh_local_info(self):
        pass

    def close(self):
        pass
