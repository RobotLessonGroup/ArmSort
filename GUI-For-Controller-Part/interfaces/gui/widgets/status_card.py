"""
机械臂状态卡片控件
用于实时监控页，显示单台机械臂的连接/工作状态
"""
from PyQt5.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel
from PyQt5.QtCore import Qt


class StatusCard(QFrame):
    """单台机械臂的状态卡片"""

    def __init__(self, arm_id: str, parent=None):
        super().__init__(parent)
        self.setObjectName("StatusCard")
        self.arm_id = arm_id
        self.setFixedHeight(96)
        self.setProperty("online", "false")
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        # 顶部：名称 + 在线圆点
        top = QHBoxLayout()
        self.name_label = QLabel(self.arm_id)
        self.name_label.setStyleSheet("color: #cdd6f4; font-size: 14px; font-weight: 600;")
        top.addWidget(self.name_label)
        top.addStretch()
        self.dot = QLabel()
        self.dot.setObjectName("OnlineDot")
        self.dot.setProperty("online", "false")
        top.addWidget(self.dot)
        layout.addLayout(top)

        # 中部：连接状态
        self.connection_label = QLabel("连接: --")
        self.connection_label.setObjectName("MetricVal")
        layout.addWidget(self.connection_label)

        # 底部：工作状态
        self.work_label = QLabel("状态: --")
        self.work_label.setObjectName("StatusOff")
        layout.addWidget(self.work_label)

    def update_status(self, status: dict):
        """根据状态字典刷新卡片"""
        online = status.get("connection") == "ONLINE"
        self.setProperty("online", "true" if online else "false")
        self.dot.setProperty("online", "true" if online else "false")
        self.connection_label.setText(
            f"连接: {'ONLINE' if online else 'OFFLINE'}  (flag: {status.get('conn_flag', '-')})"
        )
        arm_status = status.get("arm_status", "未知")
        self.work_label.setText(f"状态: {arm_status}")
        self.work_label.setObjectName("StatusOn" if online else "StatusOff")

        # 重新应用样式（属性变化需要此操作）
        self.style().unpolish(self)
        self.style().polish(self)
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)
        self.work_label.style().unpolish(self.work_label)
        self.work_label.style().polish(self.work_label)
