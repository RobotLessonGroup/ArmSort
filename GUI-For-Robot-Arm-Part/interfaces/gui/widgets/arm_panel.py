"""
机械臂独立控制面板 (ArmPanel)
- 每台机械臂一个独立面板：显示当前状态、当前任务、执行进度
- 支持模拟进入：恢复运行 / 离线 / 检修 / 故障 / 恢复
- 调用 StatusManager.change_status / get_status 真实接口
- 故障为 GUI 层模拟（后端无 FAULT 状态码）
"""
from datetime import datetime
from PyQt5.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar
)
from PyQt5.QtCore import Qt, pyqtSignal

from .. import state as gui_state


class ArmPanel(QFrame):
    """单台机械臂的独立控制面板"""

    # 状态变化信号: arm_id, displayed_status
    status_changed = pyqtSignal(str, str)

    # 后端状态码 -> 状态字符串（与 StatusManager.status_mapping 一致）
    CODE_ONLINE = "1"
    CODE_OFFLINE = "2"
    CODE_MAINTENANCE = "3"
    CODE_RECOVERY = "4"

    def __init__(self, arm_id: str, arm_info: dict, status_manager, task_simulator,
                 parent=None, large_mode: bool = False):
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

        # 任务模拟器注册本机械臂并关联信号
        self.task_sim.register_arm(self.arm_id)
        self.task_sim.task_updated.connect(self._on_task_updated)

        # 初始任务显示
        task, prog = self.task_sim.get_task(self.arm_id)
        self._update_task(task, prog)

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
        self.task_label = QLabel("--")
        self.task_label.setObjectName("MetricVal")
        task_row.addWidget(self.task_label, 1)
        layout.addLayout(task_row)

        # ---- 进度条 ----
        prog_row = QHBoxLayout()
        prog_key = QLabel("执行进度:")
        prog_key.setObjectName("MetricKey")
        prog_row.addWidget(prog_key)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        prog_row.addWidget(self.progress_bar, 1)
        self.progress_pct = QLabel("0%")
        self.progress_pct.setObjectName("MetricVal")
        self.progress_pct.setMinimumWidth(40)
        prog_row.addWidget(self.progress_pct)
        layout.addLayout(prog_row)

        # ---- 分隔 ----
        sep = QLabel("── 状态模拟 ──")
        sep.setObjectName("MetricKey")
        sep.setAlignment(Qt.AlignCenter)
        layout.addWidget(sep)

        # ---- 模拟按钮 ----
        btn_row1 = QHBoxLayout()
        self.btn_online = QPushButton("恢复运行")
        self.btn_online.setObjectName("SimBtnOnline")
        self.btn_online.setToolTip("设置状态为 ONLINE (code=1)，恢复任务执行")
        self.btn_online.clicked.connect(lambda: self._change_status(self.CODE_ONLINE))

        self.btn_offline = QPushButton("离线")
        self.btn_offline.setObjectName("SimBtnOffline")
        self.btn_offline.setToolTip("设置状态为 OFFLINE (code=2)，暂停任务")
        self.btn_offline.clicked.connect(lambda: self._change_status(self.CODE_OFFLINE))

        self.btn_maintain = QPushButton("检修")
        self.btn_maintain.setObjectName("SimBtnMaintain")
        self.btn_maintain.setToolTip("设置状态为 MAINTENANCE (code=3)，暂停任务")
        self.btn_maintain.clicked.connect(lambda: self._change_status(self.CODE_MAINTENANCE))

        self.btn_fault = QPushButton("故障")
        self.btn_fault.setObjectName("SimBtnFault")
        self.btn_fault.setToolTip("模拟进入故障（GUI 层模拟，后端无 FAULT 状态码），暂停任务")
        self.btn_fault.clicked.connect(self._enter_fault)

        self.btn_recovery = QPushButton("恢复")
        self.btn_recovery.setObjectName("SimBtnRecovery")
        self.btn_recovery.setToolTip("设置状态为 RECOVERY (code=4)")
        self.btn_recovery.clicked.connect(lambda: self._change_status(self.CODE_RECOVERY))

        for b in (self.btn_online, self.btn_offline, self.btn_maintain,
                  self.btn_fault, self.btn_recovery):
            if self._large_mode:
                b.setMinimumHeight(44)
                b.setMinimumWidth(90)
            else:
                b.setMinimumHeight(34)
            btn_row1.addWidget(b)
        layout.addLayout(btn_row1)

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

    # ---------------- 接口调用 ----------------
    def _change_status(self, code: str):
        """调用 StatusManager.change_status 下发状态控制指令"""
        if not self.sm:
            return
        try:
            ok = self.sm.change_status(self.arm_id, code)
            if ok:
                # 立即拉取一次最新状态刷新显示
                self.refresh_status()
        except Exception as e:
            print(f"[ArmPanel] change_status 异常: {e}")

    def _enter_fault(self):
        """模拟进入故障（GUI 层模拟，后端无 FAULT 状态码）

        故障不调用后端 change_status（后端仅支持 ONLINE/OFFLINE/MAINTENANCE/RECOVERY/BUSY），
        仅在 GUI 层标记并暂停任务进度。点击"恢复运行"可清除故障。
        """
        gui_state.set_fault(self.arm_id, True)
        self.task_sim.set_paused(self.arm_id, True)
        self._apply_displayed_status("FAULT")
        self.last_query.setText("已模拟进入故障 (GUI 层)")

    def refresh_status(self):
        """调用 StatusManager.get_status 拉取最新后端状态"""
        if not self.sm:
            return
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("查询中...")
        try:
            status = self.sm.get_status(self.arm_id, timeout_sec=0.5)
            if not status:
                status = "OFFLINE"
            # 合并 GUI 层故障标记
            if gui_state.get_fault(self.arm_id):
                self._apply_displayed_status("FAULT")
            else:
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
        """应用显示状态（合并后端状态与 GUI 层故障）"""
        self._displayed_status = status
        self.status_badge.setText(status)
        badge_map = {
            "ONLINE": "StatusOn",
            "OFFLINE": "StatusOff",
            "MAINTENANCE": "StatusMaintain",
            "RECOVERY": "StatusRecovery",
            "BUSY": "StatusBusy",
            "FAULT": "StatusFault",
        }
        self.status_badge.setObjectName(badge_map.get(status, "StatusOff"))
        self.setProperty("arm_state", status)

        # 刷新样式
        for w in (self, self.status_badge):
            w.style().unpolish(w)
            w.style().polish(w)

        # 暂停/恢复任务进度
        # ONLINE/RECOVERY 推进任务；OFFLINE/MAINTENANCE/FAULT/BUSY 暂停
        running = status in ("ONLINE", "RECOVERY")
        self.task_sim.set_paused(self.arm_id, not running)

        # 恢复运行时清除故障标记
        if status == "ONLINE":
            gui_state.clear_fault(self.arm_id)

        self.status_changed.emit(self.arm_id, status)

    def _on_task_updated(self, arm_id: str, task: str, progress: int):
        if arm_id != self.arm_id:
            return
        self._update_task(task, progress)

    def _update_task(self, task: str, progress: int):
        self.task_label.setText(task)
        self.progress_bar.setValue(progress)
        self.progress_pct.setText(f"{progress}%")

    def get_displayed_status(self) -> str:
        return self._displayed_status

    def close(self):
        self.task_sim.unregister_arm(self.arm_id)
