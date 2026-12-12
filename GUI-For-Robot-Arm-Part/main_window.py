"""
主窗口 (Robot Arm Part)
- 顶栏：标题 + 本机机械臂名称 + 在线指示灯 + 日间/夜间切换 + 刷新
- 侧栏：5 个页面导航
- 主区：QStackedWidget 切换 5 个子页面
- 底部连接状态栏：ROS 2 / MQTT / 设备连接状态
- 状态栏：统计信息

与 Controller 部分前端风格保持一致。
"""
import os
from datetime import datetime

from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QStackedWidget, QButtonGroup, QFrame, QStatusBar,
    QMessageBox, QDialog
)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject

from pages.overview_page import OverviewPage
from pages.arm_control_page import ArmControlPage
from pages.register_page import RegisterPage
from pages.task_monitor_page import TaskMonitorPage
from pages.settings_page import SettingsPage
from style.theme_manager import ThemeManager
from widgets.task_simulator import TaskSimulator


# ROS 2 接口（绝对导入，与 demo2 / 现有 interfaces 一致）
import rclpy
from SystemStatus.status_manager import StatusManager

# 全面桥接：连接 arm_driver 全部接口（Action / JointState / Video / Registration / Discovery / Ping）
from interfaces.arm_ros_bridge import ArmRosBridge


class RosBridge(QObject):
    """桥接类：ROS2 后台线程 → Qt 主线程跨线程信号"""
    status_received = pyqtSignal(str, str)        # arm_id, status_str
    joint_state_received = pyqtSignal(str, list)  # arm_id, joint_positions
    motion_result_received = pyqtSignal(str, int, bool, int)  # arm_id, command, success, error_code
    registration_received = pyqtSignal(dict)      # registration_dict
    discovered_received = pyqtSignal(dict)        # discovered_dict
    global_arm_status_received = pyqtSignal(str)  # status_str from /global_arm_status


class RegisterDialog(QDialog):
    """强制设备注册对话框 — 必须注册才能继续"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("首次启动 - 必须注册设备")
        self.setObjectName("RegisterDialog")
        self.resize(560, 520)
        self.setMinimumSize(480, 400)
        self.setModal(True)
        self._registered_ok = False
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QLabel("未检测到机械臂配置")
        header.setObjectName("PageHeader")
        layout.addWidget(header)

        desc = QLabel("首次启动需要生成本机配置 ~/.smartarm/arm_info.yml，请填写机械臂信息完成注册。")
        desc.setObjectName("PageDesc")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self.register_page = RegisterPage(self)
        layout.addWidget(self.register_page, 1)

        # 监听注册成功 → 自动关闭
        self.register_page.arm_registered.connect(self._on_registered)

    def _on_registered(self, arm_name: str):
        self._registered_ok = True
        self.accept()

    def closeEvent(self, event):
        """关闭窗口 = 放弃注册 = reject"""
        if self._registered_ok:
            event.accept()
        else:
            event.accept()  # 接受关闭，由 MainWindow 循环处理

    def is_registered(self) -> bool:
        return self._registered_ok


class MainWindow(QMainWindow):
    """GUI 主窗口 - Robot Arm Part 仅控制本机单台机械臂"""

    NAV_ITEMS = [
        ("设备总览", "OverviewPage"),
        ("机械臂状态", "ArmControlPage"),
        ("设备注册", "RegisterPage"),
        ("任务监控", "TaskMonitorPage"),
        ("系统设置", "SettingsPage"),
    ]

    def __init__(self):
        super().__init__()
        self.registration_cancelled = False
        self._local_arm_id = "--"
        self._local_arm_info = {}
        self.arm_bridge = None
        self.node = None
        self.status_manager = None
        self._ros_running = False
        self.resize(1280, 800)
        self.setMinimumSize(800, 600)

        # ★ 强制注册：无配置文件则弹出注册窗口，不注册不允许继续
        while not self._is_sim_mode() and not self._has_local_config():
            dialog = RegisterDialog(self)
            dialog.exec_()
            if dialog.is_registered():
                break
            # 拒绝退出 → 重新弹出注册窗口
            ret = QMessageBox.question(
                self, "必须注册",
                "未完成设备注册将无法使用机械臂控制功能。\n\n"
                "是否退出程序？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if ret == QMessageBox.Yes:
                self.registration_cancelled = True
                return

        self._load_local_arm()
        # 只有有配置或模拟模式才启动 ROS
        if self._has_local_config() or self._is_sim_mode():
            self._init_ros()
        self.setWindowTitle(f"ArmSort · 机械臂端 - {self._local_arm_id}")
        self._build_ui()
        self._wire_signals()
        self._load_style()
        # 上位机每 0.5 秒广播一次。连续 3 秒没有广播时清除过期的在线标记。
        self.connection_timeout = QTimer(self)
        self.connection_timeout.setSingleShot(True)
        self.connection_timeout.timeout.connect(lambda: self._on_global_arm_status_received("OFFLINE"))
        self._init_status_timer()
        self._refresh_all()
        QTimer.singleShot(500, self._refresh_all)

    # ---------------- ROS ----------------
    def _init_ros(self):
        """初始化 ROS 2 全面桥接 + StatusManager + TaskSimulator + 后台 spin 线程

        ArmRosBridge 连接 arm_driver 全部接口:
          [Action]   /{arm_id}/execute_arm_motion   — 运动指令 (0-10)
          [Subscribe] /{arm_id}/arm_status           — 状态反馈
          [Subscribe] /{arm_id}/joint_states         — 关节状态
          [Subscribe] /{arm_id}/image_raw/compressed — 视频流
          [Subscribe] /arm_registration              — 注册广播
          [Subscribe] /arm_discovered                — 设备发现
          [Service]   /{arm_id}/ping                 — 心跳 Ping
        """
        if not rclpy.ok():
            rclpy.init()
        self.bridge = RosBridge()

        # 创建全面桥接 (内部创建 Node + ActionClient + 订阅 + 后台 spin)
        self.arm_bridge = ArmRosBridge()
        self.arm_bridge.start()

        # 获取底层 Node 供 StatusManager 使用
        self.node = self.arm_bridge.node
        self.status_manager = StatusManager(self.node)
        self.status_manager.use_topic_cache = not self._is_sim_mode()

        self.task_simulator = TaskSimulator() if self._is_sim_mode() else None
        if self.task_simulator:
            self.task_simulator.start()

        # 桥接回调 → Qt 信号
        self._wire_bridge_callbacks()

        self._ros_running = True

    def _wire_bridge_callbacks(self):
        """将 ArmRosBridge 的回调连接到 Qt 信号，跨线程安全更新 UI。"""
        # 状态反馈
        self.arm_bridge.on_status = lambda arm_id, status: \
            self.bridge.status_received.emit(arm_id, status)

        # 关节状态
        self.arm_bridge.on_joint_state = lambda arm_id, msg: \
            self.bridge.joint_state_received.emit(
                arm_id,
                list(msg.position) if hasattr(msg, 'position') else []
            )

        # 运动结果
        self.arm_bridge.on_motion_result = lambda arm_id, cmd, success, err: \
            self.bridge.motion_result_received.emit(arm_id, cmd, success, err)

        # 注册广播
        self.arm_bridge.on_registration = lambda data: \
            self.bridge.registration_received.emit(data)

        # 发现广播
        self.arm_bridge.on_discovered = lambda data: \
            self.bridge.discovered_received.emit(data)

        # 全局在线状态 — 驱动顶栏在线指示灯
        self.arm_bridge.on_global_arm_status = lambda status: \
            self.bridge.global_arm_status_received.emit(status)

    # ---------------- 本机机械臂 ----------------
    def _is_sim_mode(self) -> bool:
        """判断是否处于模拟模式（rclpy 为桩）"""
        import sys as _sys
        rclpy_mod = _sys.modules.get("rclpy")
        return bool(rclpy_mod and getattr(rclpy_mod, "_STUB_MARKER", False))

    def _local_config_path(self) -> str:
        """本机机械臂配置路径：~/.smartarm/arm_info.yml"""
        return os.path.join(os.path.expanduser("~"), ".smartarm", "arm_info.yml")

    def _has_local_config(self) -> bool:
        """检测本机机械臂配置文件是否存在
        真实环境: 检查 ~/.smartarm/arm_info.yml
        模拟环境: 桩模块自带数据，跳过文件检测
        """
        if self._is_sim_mode():
            return True
        return os.path.exists(self._local_config_path())

    def _load_local_arm(self):
        """读取本机机械臂信息（Robot Part 仅控制本机，无法看到其他机械臂）"""
        # 尝试从本机配置读取
        try:
            from SystemConfig.arm_info import get_arm_info
            data = get_arm_info()
            normal = data.get("normal", {}) if isinstance(data, dict) else {}
            name = normal.get("name", "")
            if name:
                self._local_arm_id = name
                self._local_arm_info = {
                    "name": name,
                    "serial_no": normal.get("serial_no", "--"),
                    "production_date": normal.get("production_date", "--"),
                    "type": normal.get("types_of_robotic_arms", "--"),
                    "model": normal.get("model", "--"),
                }
                return
        except Exception as e:
            print(f"[MainWindow] 读取本机配置失败: {e}")

        # 模拟模式下使用桩数据
        if self._is_sim_mode():
            try:
                from interfaces._ros_stub import sim_known_arms, sim_arm_info
                sim_arms = sim_known_arms()
                if sim_arms:
                    self._local_arm_id = sim_arms[0]
                    self._local_arm_info = sim_arm_info(self._local_arm_id)
                    return
            except Exception:
                pass

        # 无配置且非模拟 → 不假设任何机械臂
        self._local_arm_id = "--"
        self._local_arm_info = {"name": "--", "serial_no": "--", "type": "--", "model": "--"}

    def _get_arm_list(self):
        """返回本机机械臂列表（始终只有一台）"""
        return [(self._local_arm_id, self._local_arm_info)]

    # ---------------- UI ----------------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.top_bar = self._build_top_bar()
        root.addWidget(self.top_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.side_bar = self._build_side_bar()
        body.addWidget(self.side_bar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("ContentArea")
        self.overview_page = OverviewPage(self.status_manager, self.task_simulator, arm_bridge=self.arm_bridge)
        self.arm_control_page = ArmControlPage(self.status_manager, self.task_simulator, arm_bridge=self.arm_bridge)
        self.register_page = RegisterPage()
        self.task_monitor_page = TaskMonitorPage(self.status_manager, self.task_simulator)
        self.settings_page = SettingsPage()
        for page in (self.overview_page, self.arm_control_page,
                     self.register_page, self.task_monitor_page, self.settings_page):
            self.stack.addWidget(page)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        # 底部连接状态栏
        self.connection_bar = self._build_connection_bar()
        root.addWidget(self.connection_bar)

        self.setStatusBar(self._build_status_bar())

    def _reload_frame_styles(self):
        """主题切换后强制刷新 QFrame 样式"""
        for frame in (self.top_bar, self.side_bar, self.connection_bar):
            if frame is not None:
                frame.style().unpolish(frame)
                frame.style().polish(frame)

    def _build_top_bar(self) -> QWidget:
        top = QFrame()
        top.setObjectName("TopBar")
        top.setFixedHeight(72)
        layout = QHBoxLayout(top)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(16)

        title = QLabel("ArmSort · 机械臂端")
        title.setObjectName("TitleLabel")
        layout.addWidget(title)

        sub = QLabel("·  ROS 2 Robot Arm Control  ·")
        sub.setObjectName("SubLabel")
        layout.addWidget(sub)
        layout.addStretch()

        # 本机机械臂名称（只读显示，非下拉选择）
        layout.addWidget(QLabel("本机机械臂:"))
        self.arm_name_label = QLabel(self._local_arm_id)
        self.arm_name_label.setObjectName("MetricValAccent")
        layout.addWidget(self.arm_name_label)

        self.online_dot = QLabel()
        self.online_dot.setObjectName("OnlineDot")
        self.online_dot.setProperty("online", "false")
        self.online_dot.setFixedSize(12, 12)
        layout.addWidget(self.online_dot)
        self.online_label = QLabel("离线")
        self.online_label.setObjectName("StatusOff")
        layout.addWidget(self.online_label)

        self.theme_btn = QPushButton("夜间")
        self.theme_btn.setObjectName("PrimaryBtn")
        self.theme_btn.setToolTip("切换日间/夜间模式")
        self.theme_btn.setFixedWidth(60)
        self.theme_btn.clicked.connect(self._toggle_theme)
        layout.addWidget(self.theme_btn)

        self.refresh_all_btn = QPushButton("刷新状态")
        self.refresh_all_btn.setObjectName("PrimaryBtn")
        layout.addWidget(self.refresh_all_btn)

        return top

    def _build_side_bar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("SideBar")
        layout = QVBoxLayout(side)
        layout.setContentsMargins(0, 12, 0, 12)
        layout.setSpacing(2)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []
        for i, (name, _) in enumerate(self.NAV_ITEMS):
            btn = QPushButton(f"   {name}")
            btn.setCheckable(True)
            btn.setMinimumHeight(48)
            btn.clicked.connect(lambda _, idx=i: self._switch_page(idx))
            self.nav_group.addButton(btn, i)
            self.nav_buttons.append(btn)
            layout.addWidget(btn)
        self.nav_buttons[0].setChecked(True)

        layout.addStretch()
        version = QLabel("v1.0.0")
        version.setObjectName("VersionLabel")
        version.setAlignment(Qt.AlignCenter)
        layout.addWidget(version)
        return side

    def _build_connection_bar(self) -> QWidget:
        """底部连接状态栏：显示 ROS 2 / MQTT / 设备连接状态"""
        bar = QFrame()
        bar.setObjectName("ConnectionBar")
        bar.setFixedHeight(32)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(24)

        # ROS 2 连接
        self.conn_ros_dot = QLabel()
        self.conn_ros_dot.setObjectName("ConnDot")
        self.conn_ros_dot.setProperty("conn", "off")
        self.conn_ros_dot.setFixedSize(10, 10)
        layout.addWidget(self.conn_ros_dot)
        self.conn_ros_label = QLabel("ROS 2: 未连接")
        self.conn_ros_label.setObjectName("ConnLabel")
        layout.addWidget(self.conn_ros_label)

        # 分隔
        sep1 = QLabel("|")
        sep1.setObjectName("ConnSep")
        layout.addWidget(sep1)

        # MQTT 连接
        self.conn_mqtt_dot = QLabel()
        self.conn_mqtt_dot.setObjectName("ConnDot")
        self.conn_mqtt_dot.setProperty("conn", "off")
        self.conn_mqtt_dot.setFixedSize(10, 10)
        layout.addWidget(self.conn_mqtt_dot)
        self.conn_mqtt_label = QLabel("MQTT: 未连接")
        self.conn_mqtt_label.setObjectName("ConnLabel")
        layout.addWidget(self.conn_mqtt_label)

        # 分隔
        sep2 = QLabel("|")
        sep2.setObjectName("ConnSep")
        layout.addWidget(sep2)

        # 设备状态
        self.conn_device_dot = QLabel()
        self.conn_device_dot.setObjectName("ConnDot")
        self.conn_device_dot.setProperty("conn", "off")
        self.conn_device_dot.setFixedSize(10, 10)
        layout.addWidget(self.conn_device_dot)
        self.conn_device_label = QLabel("设备: 离线")
        self.conn_device_label.setObjectName("ConnLabel")
        layout.addWidget(self.conn_device_label)

        layout.addStretch()

        # 右侧：本机机械臂状态
        self.conn_arm_status = QLabel(f"{self._local_arm_id}: --")
        self.conn_arm_status.setObjectName("ConnArmStatus")
        layout.addWidget(self.conn_arm_status)

        return bar

    def _build_status_bar(self) -> QStatusBar:
        sb = QStatusBar()
        sb.setObjectName("StatusBar")
        self.lbl_pages = QLabel("当前页: 设备总览")
        self.lbl_time = QLabel("")
        for w in (self.lbl_pages, self.lbl_time):
            sb.addPermanentWidget(w)
        return sb

    # ---------------- 主题 ----------------
    def _load_style(self):
        mode = ThemeManager.current_mode()
        ThemeManager.apply(mode)
        self.theme_btn.setText("夜间" if mode == "light" else "日间")

    def _toggle_theme(self):
        current = ThemeManager.current_mode()
        new_mode = "light" if current == "dark" else "dark"
        ThemeManager.apply(new_mode)
        self.theme_btn.setText("夜间" if new_mode == "light" else "日间")
        self.settings_page.set_theme_mode(new_mode)
        # 强制刷新顶部栏/侧栏/连接栏背景样式
        self._reload_frame_styles()

    # ---------------- 信号 ----------------
    def _wire_signals(self):
        self.refresh_all_btn.clicked.connect(self._refresh_all)
        self.register_page.arm_registered.connect(self._on_arm_registered)
        self.settings_page.shutdown_requested.connect(self.close)

        # 桥接信号 — 跨线程更新 UI
        self.bridge.status_received.connect(self._on_status_received)
        self.bridge.joint_state_received.connect(self._on_joint_state_received)
        self.bridge.motion_result_received.connect(self._on_motion_result_received)
        self.bridge.registration_received.connect(self._on_registration_received)
        self.bridge.discovered_received.connect(self._on_discovered_received)
        self.bridge.global_arm_status_received.connect(self._on_global_arm_status_received)

        self._arm_panel_signals = []

    def _on_status_received(self, arm_id: str, status: str):
        """状态反馈回调：更新连接栏"""
        if self.status_manager.use_topic_cache:
            self.status_manager.observe_status(arm_id, status)

    def _on_joint_state_received(self, arm_id: str, positions: list):
        """关节状态回调"""
        if positions:
            self.conn_arm_status.setToolTip(
                f"{arm_id} 关节: {[f'{p:.2f}' for p in positions]}"
            )

    def _on_motion_result_received(self, arm_id: str, command: int, success: bool, error_code: int):
        """运动指令结果回调"""
        label = ArmRosBridge.get_motion_label(command)
        verb = "成功" if success else f"失败 (err={error_code})"
        self.task_monitor_page.append_log(arm_id, f"运动指令: {label} → {verb}")

    def _on_registration_received(self, data: dict):
        """注册广播回调"""
        name = data.get('name', '?')
        self.task_monitor_page.append_log(name, f"收到注册广播 (serial={data.get('serial_no', '?')})")

    def _on_discovered_received(self, data: dict):
        """发现广播回调"""
        name = data.get('name', '?')
        self.task_monitor_page.append_log(name, f"收到发现广播 (serial={data.get('serial_no', '?')})")

    def _on_global_arm_status_received(self, status: str):
        online = status.strip().upper() in ("AVAILABLE", "ONLINE", "BUSY")
        if online:
            self.connection_timeout.start(3000)
        else:
            self.connection_timeout.stop()
        self.online_dot.setProperty("online", "true" if online else "false")
        self.online_label.setText("在线" if online else "离线")
        self.online_label.setObjectName("StatusOn" if online else "StatusOff")
        for w in (self.online_dot, self.online_label):
            w.style().unpolish(w)
            w.style().polish(w)

    # ---------------- 行为 ----------------
    def _switch_page(self, index: int):
        self.stack.setCurrentIndex(index)
        name = self.NAV_ITEMS[index][0]
        self.lbl_pages.setText(f"当前页: {name}")

    def _refresh_all(self):
        """全局刷新：重新加载本机机械臂信息 → 分发到各页 → 订阅全部 arm_driver 话题"""
        self._load_local_arm()

        # 订阅本机机械臂的全部 arm_driver 话题
        # (/{arm_id}/arm_status, /{arm_id}/joint_states, /{arm_id}/image_raw/compressed)
        try:
            if self.arm_bridge.local_arm_id != self._local_arm_id:
                self._on_global_arm_status_received("OFFLINE")
            self.arm_bridge.select_local_arm(self._local_arm_id)
        except Exception as exc:
            self._on_global_arm_status_received("OFFLINE")
            print(f"[MainWindow] 订阅机械臂状态失败: {exc}")

        # 更新顶栏机械臂名称
        self.arm_name_label.setText(self._local_arm_id)
        self.setWindowTitle(f"ArmSort · 机械臂端 - {self._local_arm_id}")

        # 分发到各页
        arm_list = self._get_arm_list()
        self.overview_page.set_arm_list(arm_list)
        self.overview_page.refresh_local_info()
        self.arm_control_page.set_arm_list(arm_list)
        self.task_monitor_page.set_arm_list(arm_list)

    def _on_arm_registered(self, arm_name: str):
        """注册页注册新机械臂 → 重新加载本机信息"""
        self.task_monitor_page.append_log(arm_name, "注册成功（create_arm_config）")
        self._refresh_all()

    def _init_status_timer(self):
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(2000)
        self.status_timer.timeout.connect(self._update_status_bar)
        self.status_timer.start()

    def _update_status_bar(self):
        self.lbl_time.setText(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

        # ROS 2 连接状态
        ros_ok = rclpy.ok()
        if ros_ok:
            self.conn_ros_dot.setProperty("conn", "on")
            self.conn_ros_label.setText("ROS 2: 已连接")
        else:
            self.conn_ros_dot.setProperty("conn", "off")
            self.conn_ros_label.setText("ROS 2: 未连接")
        self.conn_ros_dot.style().unpolish(self.conn_ros_dot)
        self.conn_ros_dot.style().polish(self.conn_ros_dot)

        # MQTT 连接状态（从本机配置读取 MQTT 信息判断）
        try:
            from SystemConfig.arm_info import get_arm_info
            data = get_arm_info()
            mqtt = data.get("mqtt", {}) if isinstance(data, dict) else {}
            mqtt_ip = mqtt.get("ip", "")
            if mqtt_ip and mqtt_ip != "--":
                self.conn_mqtt_dot.setProperty("conn", "on")
                self.conn_mqtt_label.setText(f"MQTT: {mqtt_ip}:{mqtt.get('port', '--')}")
            else:
                self.conn_mqtt_dot.setProperty("conn", "off")
                self.conn_mqtt_label.setText("MQTT: 未配置")
        except Exception:
            self.conn_mqtt_dot.setProperty("conn", "off")
            self.conn_mqtt_label.setText("MQTT: 未配置")
        self.conn_mqtt_dot.style().unpolish(self.conn_mqtt_dot)
        self.conn_mqtt_dot.style().polish(self.conn_mqtt_dot)

        # 设备状态（底部连接栏）
        if self.status_manager is None:
            return
        try:
            status = self.status_manager.get_status(self._local_arm_id, timeout_sec=0.3)
            if status:
                self.conn_device_dot.setProperty("conn", "on")
                self.conn_device_label.setText(f"设备: {status}")
                self.conn_arm_status.setText(f"{self._local_arm_id}: {status}")
            else:
                self.conn_device_dot.setProperty("conn", "off")
                self.conn_device_label.setText("设备: --")
                self.conn_arm_status.setText(f"{self._local_arm_id}: --")
        except Exception:
            self.conn_device_dot.setProperty("conn", "off")
            self.conn_device_label.setText("设备: 查询失败")
            self.conn_arm_status.setText(f"{self._local_arm_id}: 查询失败")
        self.conn_device_dot.style().unpolish(self.conn_device_dot)
        self.conn_device_dot.style().polish(self.conn_device_dot)

    # ---------------- 关闭 ----------------
    def closeEvent(self, event):
        ret = QMessageBox.question(
            self, "退出", "确认退出？后台 ROS 2 线程将被清理。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if ret != QMessageBox.Yes:
            event.ignore()
            return
        self.connection_timeout.stop()
        self.status_timer.stop()
        # 停止各页定时器
        for page in (self.overview_page, self.arm_control_page,
                     self.task_monitor_page, self.task_simulator):
            try:
                if page is not None:
                    page.stop() if page is self.task_simulator else page.close()
            except Exception:
                pass
        # 停止 ROS 2 全面桥接
        self._ros_running = False
        try:
            self.arm_bridge.stop()
        except Exception:
            pass
        try:
            rclpy.shutdown()
        except Exception:
            pass
        event.accept()
