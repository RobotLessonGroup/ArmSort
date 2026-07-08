"""
机械臂状态面板 (ArmPanel)
- 显示当前状态、当前任务、设备信息
- 支持操作员手动更改状态: 可用 / 离线 / 检修 / 故障
- "当前任务": 状态为 BUSY 时显示"分拣物品"，否则"无"
"""
from datetime import datetime
from PyQt5.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
)
from PyQt5.QtCore import Qt, pyqtSignal


class ArmPanel(QFrame):
    """单台机械臂的状态面板（显示 + 状态切换）"""

    status_changed = pyqtSignal(str, str)

    def __init__(self, arm_id: str, arm_info: dict, status_manager, task_simulator,
                 parent=None, large_mode: bool = False, arm_bridge=None):
        super().__init__(parent)
        self.arm_id = arm_id
        self.arm_info = arm_info or {}
        self.sm = status_manager
        self.task_sim = task_simulator
        self._displayed_status = "OFFLINE"
        self._large_mode = large_mode

        self.setObjectName("ArmPanel")
        if large_mode:
            self.setProperty("large", "true")
        self.setProperty("arm_state", "OFFLINE")
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        if self._large_mode:
            layout.setContentsMargins(32, 24, 32, 24)
            layout.setSpacing(16)
        else:
            layout.setContentsMargins(16, 12, 16, 12)
            layout.setSpacing(8)

        # ---- 顶部：名称 + 状态徽章 ----
        top = QHBoxLayout()
        name = QLabel(self.arm_id)
        name.setObjectName("MetricValAccent")
        top.addWidget(name)
        top.addStretch()
        self.status_badge = QLabel("OFFLINE")
        self.status_badge.setObjectName("StatusOff")
        top.addWidget(self.status_badge)
        layout.addLayout(top)

        # ---- 信息行 ----
        sn = self.arm_info.get("serial_no", self.arm_info.get("serial_number", "--"))
        tp = self.arm_info.get("type", self.arm_info.get("types_of_robotic_arms", "--"))
        model = self.arm_info.get("model", "--")
        info = QLabel(f"序列号: {sn}    类型: {tp}    型号: {model}")
        info.setObjectName("MetricKey")
        layout.addWidget(info)

        # ---- 当前任务 ----
        task_row = QHBoxLayout()
        task_key = QLabel("当前任务:")
        task_key.setObjectName("MetricKey")
        task_row.addWidget(task_key)
        self.task_label = QLabel("无")
        self.task_label.setObjectName("MetricVal")
        task_row.addWidget(self.task_label, 1)
        layout.addLayout(task_row)

        # ---- 状态切换 ----
        sep = QLabel("── 状态切换 ──")
        sep.setObjectName("MetricKey")
        sep.setAlignment(Qt.AlignCenter)
        layout.addWidget(sep)

        btn_row = QHBoxLayout()
        self.btn_available = QPushButton("可用")
        self.btn_available.setObjectName("SimBtnOnline")
        self.btn_available.setToolTip("设置状态为 AVAILABLE")
        self.btn_available.clicked.connect(lambda: self._change_status("1"))

        self.btn_offline = QPushButton("离线")
        self.btn_offline.setObjectName("SimBtnOffline")
        self.btn_offline.setToolTip("设置状态为 OFFLINE")
        self.btn_offline.clicked.connect(lambda: self._change_status("2"))

        self.btn_maintain = QPushButton("检修")
        self.btn_maintain.setObjectName("SimBtnMaintain")
        self.btn_maintain.setToolTip("设置状态为 MAINTENANCE")
        self.btn_maintain.clicked.connect(lambda: self._change_status("3"))

        self.btn_fault = QPushButton("故障")
        self.btn_fault.setObjectName("SimBtnFault")
        self.btn_fault.setToolTip("设置状态为 Stop（急停/故障）")
        self.btn_fault.clicked.connect(lambda: self._change_status("Stop"))

        for b in (self.btn_available, self.btn_offline, self.btn_maintain, self.btn_fault):
            if self._large_mode:
                b.setMinimumHeight(44)
                b.setMinimumWidth(90)
            else:
                b.setMinimumHeight(34)
            btn_row.addWidget(b)
        layout.addLayout(btn_row)

        # ---- 刷新状态 ----
        btn_row2 = QHBoxLayout()
        self.btn_refresh = QPushButton("刷新状态")
        self.btn_refresh.setObjectName("PrimaryBtn")
        if self._large_mode:
            self.btn_refresh.setFixedWidth(140)
            self.btn_refresh.setMinimumHeight(40)
        else:
            self.btn_refresh.setFixedWidth(120)
        self.btn_refresh.clicked.connect(self.refresh_status)
        btn_row2.addWidget(self.btn_refresh)
        btn_row2.addStretch()
        self.last_query = QLabel("尚未查询")
        self.last_query.setObjectName("MetricKey")
        btn_row2.addWidget(self.last_query)
        layout.addLayout(btn_row2)

        layout.addStretch()

    # ---------------- 状态控制 ----------------
    def _change_status(self, code: str):
        """调用 StatusManager.change_status 下发状态变更（写入 /{arm_id}/arm_status_control）"""
        if not self.sm:
            return
        try:
            ok = self.sm.change_status(self.arm_id, code)
            if ok:
                self.refresh_status()
        except Exception as e:
            print(f"[ArmPanel] change_status 异常: {e}")

    def refresh_status(self):
        """调用 StatusManager.get_status 拉取最新后端状态（只读）"""
        if not self.sm:
            return
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("查询中...")
        try:
            status = self.sm.get_status(self.arm_id, timeout_sec=0.5)
            if not status:
                status = "OFFLINE"
            self._apply_displayed_status(status)
            ts = datetime.now().strftime("%H:%M:%S")
            self.last_query.setText(f"后端状态: {status}  @ {ts}")
        except Exception as e:
            self.last_query.setText(f"查询失败: {e}")
        finally:
            self.btn_refresh.setEnabled(True)
            self.btn_refresh.setText("刷新状态")

    # ---------------- 显示更新 ----------------
    def _apply_displayed_status(self, status: str):
        """应用显示状态"""
        self._displayed_status = status
        # Stop → FAULT 显示
        display = "FAULT" if status == "Stop" else status
        self.status_badge.setText(display)
        badge_map = {
            "AVAILABLE": "StatusOn",
            "ONLINE": "StatusOn",
            "OFFLINE": "StatusOff",
            "MAINTENANCE": "StatusMaintain",
            "RECOVERY": "StatusRecovery",
            "BUSY": "StatusBusy",
            "Stop": "StatusFault",
            "FAULT": "StatusFault",
        }
        self.status_badge.setObjectName(badge_map.get(status, "StatusOff"))
        self.setProperty("arm_state", status)

        for w in (self, self.status_badge):
            w.style().unpolish(w)
            w.style().polish(w)

        # 当前任务: BUSY → "分拣物品", 其他 → "无"
        if status == "BUSY":
            self.task_label.setText("分拣物品")
        else:
            self.task_label.setText("无")

        self.status_changed.emit(self.arm_id, status)

    def get_displayed_status(self) -> str:
        return self._displayed_status

    def close(self):
        pass
