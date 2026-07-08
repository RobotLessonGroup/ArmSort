"""
机械臂状态卡片控件
用于实时监控页，显示单台机械臂的工作状态

参考 MainPart planning_monitor_node.py:
  connection: "AVAILABLE" / "OFFLINE"  (由 joint_states position[0] 判定)
  arm_status: "AVAILABLE" / "OFFLINE" / "MAINTENANCE" / "RECOVERY" / "BUSY" / "Stop"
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
        layout.setContentsMargins(12, 6, 12, 6)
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

        # 工作状态
        self.work_label = QLabel("状态: --")
        self.work_label.setObjectName("StatusOff")
        layout.addWidget(self.work_label)

    def update_status(self, status: dict):
        """
        根据状态字典刷新卡片。

        MainPart planning_monitor_node 中:
          connection: "AVAILABLE" (conn_flag=1.0) / "OFFLINE" (conn_flag=0.0)
          arm_status: 由 status_node 发布的 manual_state_val

        急停时 joint position=[0.0]*6 → connection="OFFLINE"，
        但 arm_status="Stop"，需区分"急停停止"和"真正离线"。
        """
        conn = status.get("connection", "OFFLINE")
        arm_status = status.get("arm_status", "未知")

        # 检测急停 Stop 状态（参考 MainPart status_node status_mapping: "Stop"/"STOP"）
        is_stopped = arm_status.strip().lower() in ("stop", "stopped")

        if is_stopped:
            # 急停状态：红色警告
            self.setProperty("online", "stopped")
            self.dot.setProperty("online", "stopped")
            self.work_label.setText("状态: ⛔ 急停 (STOP)")
            self.work_label.setObjectName("")
            self.work_label.setStyleSheet("color: #f38ba8; font-weight: 700;")
        elif conn == "AVAILABLE":
            self.setProperty("online", "true")
            self.dot.setProperty("online", "true")
            self.work_label.setText(f"状态: {arm_status}")
            self.work_label.setObjectName("StatusOn")
            self.work_label.setStyleSheet("")
        else:
            self.setProperty("online", "false")
            self.dot.setProperty("online", "false")
            self.work_label.setText(f"状态: {arm_status}")
            self.work_label.setObjectName("StatusOff")
            self.work_label.setStyleSheet("")

        self.style().unpolish(self)
        self.style().polish(self)
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)
        self.work_label.style().unpolish(self.work_label)
        self.work_label.style().polish(self.work_label)
