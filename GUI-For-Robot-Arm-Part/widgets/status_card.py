"""
机械臂状态卡片控件
用于设备总览页，显示单台机械臂的连接/工作状态
"""
from PyQt5.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel
from PyQt5.QtCore import Qt


class StatusCard(QFrame):
    """单台机械臂的状态卡片"""

    # 状态 -> 在线标记 (ONLINE/RECOVERY 视为可工作)
    WORKING_STATES = ("ONLINE", "RECOVERY")

    def __init__(self, arm_id: str, parent=None):
        super().__init__(parent)
        self.setObjectName("StatusCard")
        self.arm_id = arm_id
        self.setFixedHeight(110)
        self.setProperty("online", "false")
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        # 顶部：名称 + 在线圆点
        top = QHBoxLayout()
        self.name_label = QLabel(self.arm_id)
        self.name_label.setObjectName("MetricVal")
        top.addWidget(self.name_label)
        top.addStretch()
        self.dot = QLabel()
        self.dot.setObjectName("OnlineDot")
        self.dot.setProperty("online", "false")
        self.dot.setFixedSize(12, 12)
        top.addWidget(self.dot)
        layout.addLayout(top)

        # 中部：序列号/类型
        self.info_label = QLabel("SN: --  |  类型: --")
        self.info_label.setObjectName("MetricKey")
        layout.addWidget(self.info_label)

        # 底部：工作状态
        self.work_label = QLabel("状态: --")
        self.work_label.setObjectName("StatusOff")
        layout.addWidget(self.work_label)

    def update_status(self, status: str, arm_info: dict = None):
        """根据状态字符串与可选的机械臂信息刷新卡片

        :param status: 状态字符串 (ONLINE/OFFLINE/MAINTENANCE/RECOVERY/BUSY/FAULT)
        :param arm_info: 可选的机械臂信息字典 (serial_no, type, model)
        """
        online = status in self.WORKING_STATES
        self.setProperty("online", "true" if online else "false")
        self.dot.setProperty("online", "true" if online else "false")

        # 信息行
        if arm_info:
            sn = arm_info.get("serial_no", arm_info.get("serial_number", "--"))
            tp = arm_info.get("type", arm_info.get("types_of_robotic_arms", "--"))
            self.info_label.setText(f"SN: {sn}  |  类型: {tp}")
        else:
            self.info_label.setText(f"SN: --  |  类型: --")

        # 状态行 + 颜色
        self.work_label.setText(f"状态: {status}")
        obj_map = {
            "ONLINE": "StatusOn",
            "OFFLINE": "StatusOff",
            "MAINTENANCE": "StatusMaintain",
            "RECOVERY": "StatusRecovery",
            "BUSY": "StatusBusy",
            "FAULT": "StatusFault",
        }
        self.work_label.setObjectName(obj_map.get(status, "StatusOff"))

        # 重新应用样式（属性变化需要此操作）
        self.style().unpolish(self)
        self.style().polish(self)
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)
        self.work_label.style().unpolish(self.work_label)
        self.work_label.style().polish(self.work_label)
