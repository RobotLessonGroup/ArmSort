"""
机械臂状态卡片控件 — 现代卡片式
"""
from PyQt5.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel
from PyQt5.QtCore import Qt


class StatusCard(QFrame):
    """单台机械臂的状态卡片"""

    def __init__(self, arm_id: str, parent=None):
        super().__init__(parent)
        self.setObjectName("StatusCard")
        self.arm_id = arm_id
        self.setFixedHeight(88)
        self.setMinimumWidth(200)
        self.setStyleSheet("""
            QFrame#StatusCard {
                background: #ffffff;
                border: 1px solid #f0f0f0;
                border-radius: 12px;
                padding: 12px;
            }
            QFrame#StatusCard[online="true"] { border-left: 3px solid #52c41a; }
            QFrame#StatusCard[online="false"] { border-left: 3px solid #d9d9d9; }
            QFrame#StatusCard[online="stopped"] { border-left: 3px solid #f5222d; }
        """)
        self.setProperty("online", "false")
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        top = QHBoxLayout()
        self.name_label = QLabel(self.arm_id)
        self.name_label.setStyleSheet("color: #262626; font-size: 14px; font-weight: 600; background: transparent; border: none;")
        top.addWidget(self.name_label)
        top.addStretch()
        self.dot = QLabel()
        self.dot.setObjectName("OnlineDot")
        self.dot.setProperty("online", "false")
        top.addWidget(self.dot)
        layout.addLayout(top)

        self.work_label = QLabel("状态: --")
        self.work_label.setStyleSheet("color: #8c8c8c; font-size: 12px; background: transparent; border: none;")
        layout.addWidget(self.work_label)

    def update_status(self, status: dict):
        conn = status.get("connection", "OFFLINE")
        arm_status = status.get("arm_status", "未知")
        is_stopped = arm_status.strip().lower() in ("stop", "stopped")

        if is_stopped:
            self.setProperty("online", "stopped")
            self.dot.setProperty("online", "stopped")
            self.work_label.setText("状态: ⛔ 急停 (STOP)")
            self.work_label.setStyleSheet("color: #f5222d; font-weight: 700; font-size: 12px; background: transparent; border: none;")
        elif conn == "AVAILABLE":
            self.setProperty("online", "true")
            self.dot.setProperty("online", "true")
            self.work_label.setText(f"状态: {arm_status}")
            self.work_label.setStyleSheet("color: #52c41a; font-weight: 600; font-size: 12px; background: transparent; border: none;")
        else:
            self.setProperty("online", "false")
            self.dot.setProperty("online", "false")
            self.work_label.setText(f"状态: {arm_status}")
            self.work_label.setStyleSheet("color: #8c8c8c; font-size: 12px; background: transparent; border: none;")

        for w in (self, self.dot):
            w.style().unpolish(w)
            w.style().polish(w)
