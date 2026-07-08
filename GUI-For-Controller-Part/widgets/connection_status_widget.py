"""
GUI 连接状态指示器控件

显示 GUI 与 ROS 2 注册中心的连接和心跳状态：
  - ROS 2 连接指示器（绿/红圆点）
  - GUI 注册状态（已注册/未注册）
  - 心跳计数 + 时延监测（绿/黄/红，对应 ping 节点 5s 看门狗）
  - 收到引导计数
"""
import time
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy
from PyQt5.QtCore import Qt, QTimer


class ConnectionStatusWidget(QFrame):
    """显示与 ROS 2 注册中心的连接状态"""

    # 看门狗阈值（对齐 MainPart planning_ping_node 的 5.0s）
    WATCHDOG_THRESHOLD = 5.0
    WARN_THRESHOLD = 4.0  # 超过此值为黄色警告

    def __init__(self, gui_reg_ctrl=None, parent=None):
        """
        :param gui_reg_ctrl: GuiRegistrationController 实例（可选，后续绑定）
        """
        super().__init__(parent)
        self.setObjectName("ConnectionStatusWidget")
        self.gui_reg_ctrl = gui_reg_ctrl
        self._ros_connected = False
        self._gui_registered = False
        self._heartbeat_count = 0
        self._last_hb_time = 0.0
        self._stale_level = 0  # 0=正常, 1=警告, 2=超时

        self._build_ui()
        self._start_timer()

    def _build_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 2)
        layout.setSpacing(6)

        # ---- ROS 2 连接灯 ----
        self.ros_dot = QLabel()
        self.ros_dot.setObjectName("OnlineDot")
        self.ros_dot.setProperty("online", "false")
        self.ros_dot.setFixedSize(10, 10)
        layout.addWidget(self.ros_dot)

        self.ros_label = QLabel("ROS2: --")
        self.ros_label.setStyleSheet("color: #6c7086; font-size: 11px;")
        layout.addWidget(self.ros_label)

        # 分隔
        sep1 = QLabel("|")
        sep1.setStyleSheet("color: #45475a; font-size: 11px;")
        layout.addWidget(sep1)

        # ---- GUI 注册状态灯 ----
        self.gui_dot = QLabel()
        self.gui_dot.setObjectName("OnlineDot")
        self.gui_dot.setProperty("online", "false")
        self.gui_dot.setFixedSize(10, 10)
        layout.addWidget(self.gui_dot)

        self.gui_label = QLabel("GUI: 未注册")
        self.gui_label.setStyleSheet("color: #6c7086; font-size: 11px;")
        layout.addWidget(self.gui_label)

        # 分隔
        sep2 = QLabel("|")
        sep2.setStyleSheet("color: #45475a; font-size: 11px;")
        layout.addWidget(sep2)

        # ---- 心跳状态 ----
        self.hb_dot = QLabel()
        self.hb_dot.setObjectName("OnlineDot")
        self.hb_dot.setProperty("online", "false")
        self.hb_dot.setFixedSize(10, 10)
        layout.addWidget(self.hb_dot)

        self.hb_label = QLabel("♥: 0")
        self.hb_label.setStyleSheet("color: #6c7086; font-size: 11px;")
        layout.addWidget(self.hb_label)

        layout.addStretch()

        # 自适应宽度
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def set_controller(self, gui_reg_ctrl):
        """绑定 GuiRegistrationController 实例"""
        self.gui_reg_ctrl = gui_reg_ctrl

    def _start_timer(self):
        """每秒刷新一次状态"""
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()

    def _stale_color(self, seconds_since_hb: float) -> tuple:
        """
        根据距上次心跳的秒数返回 (dot_property, label_color, stale_level)
        - 正常 (< 4s):   green
        - 警告 (4~5s):   yellow (接近 5s 看门狗)
        - 超时 (> 5s):   red (ping 节点已判定离线)
        """
        if seconds_since_hb < 0:
            return ("false", "#6c7086", 0)
        elif seconds_since_hb < self.WARN_THRESHOLD:
            return ("true", "#a6e3a1", 0)    # 绿 — 正常
        elif seconds_since_hb < self.WATCHDOG_THRESHOLD:
            return ("true", "#f9e2af", 1)    # 黄 — 接近超时
        else:
            return ("false", "#f38ba8", 2)   # 红 — 已超时

    def _refresh(self):
        """从控制器拉取最新状态并更新 UI"""
        if self.gui_reg_ctrl is None:
            return

        try:
            status = self.gui_reg_ctrl.get_status()
        except Exception:
            return

        now = time.time()

        # ROS 2 连接
        ros_ok = status.get("ros_connected", False)
        if ros_ok != self._ros_connected:
            self._ros_connected = ros_ok
            self.ros_dot.setProperty("online", "true" if ros_ok else "false")
            self.ros_label.setText("ROS2: 已连接" if ros_ok else "ROS2: 未连接")
            self.ros_label.setStyleSheet(
                "color: #a6e3a1; font-size: 11px;" if ros_ok
                else "color: #f38ba8; font-size: 11px;"
            )
            self.ros_dot.style().unpolish(self.ros_dot)
            self.ros_dot.style().polish(self.ros_dot)

        # GUI 注册状态
        gui_ok = status.get("gui_registered", False)
        if gui_ok != self._gui_registered:
            self._gui_registered = gui_ok
            self.gui_dot.setProperty("online", "true" if gui_ok else "false")
            self.gui_label.setText("GUI: 已注册" if gui_ok else "GUI: 未注册")
            self.gui_label.setStyleSheet(
                "color: #a6e3a1; font-size: 11px;" if gui_ok
                else "color: #f38ba8; font-size: 11px;"
            )
            self.gui_dot.style().unpolish(self.gui_dot)
            self.gui_dot.style().polish(self.gui_dot)

        # 心跳计数 + 时延
        hb = status.get("heartbeat_count", 0)
        last_hb = status.get("last_heartbeat", 0.0)
        stale_sec = now - last_hb if last_hb > 0 else -1.0

        dot_prop, hb_color, stale_lv = self._stale_color(stale_sec)

        if hb != self._heartbeat_count or stale_lv != self._stale_level:
            self._heartbeat_count = hb
            self._stale_level = stale_lv
            self._last_hb_time = last_hb

            # 设置心跳点颜色
            self.hb_dot.setProperty("online", dot_prop)
            self.hb_dot.style().unpolish(self.hb_dot)
            self.hb_dot.style().polish(self.hb_dot)

            # 心跳文本：显示计数 + 时延
            if stale_lv == 0:
                stale_text = ""
            elif stale_lv == 1:
                stale_text = f" ⚠{stale_sec:.0f}s"
            else:
                stale_text = f" ✗{stale_sec:.0f}s"

            self.hb_label.setText(f"♥: {hb}{stale_text}")
            self.hb_label.setStyleSheet(f"color: {hb_color}; font-size: 11px;")

    def close(self):
        """停止定时器"""
        if self._timer:
            self._timer.stop()
