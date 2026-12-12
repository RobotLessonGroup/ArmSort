"""
主窗口
- 顶栏：标题 + 全局机械臂选择 + 在线指示灯
- 侧栏：5 个页面导航
- 主区：QStackedWidget 切换 5 个子页面
- 状态栏：ROS2 状态、统计信息
"""
import os
import yaml
from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QStackedWidget, QButtonGroup, QFrame, QStatusBar, QMessageBox
)
from PyQt5.QtCore import Qt, QTimer

from pages.device_page import DevicePage
from pages.overview_page import OverviewPage
from pages.monitor_page import MonitorPage
from pages.task_page import TaskPage
from pages.statistics_page import StatisticsPage
from pages.settings_page import SettingsPage
from style.theme_manager import ThemeManager
from widgets.connection_status_widget import ConnectionStatusWidget

# 退出时统一清理
from interfaces.Communication.image_controller import shutdown_all_image_controllers


class MainWindow(QMainWindow):
    """GUI 主窗口"""

    NAV_ITEMS = [
        ("总览", "OverviewPage"),
        ("设备管理", "DevicePage"),
        ("实时监控", "MonitorPage"),
        ("任务调度", "TaskPage"),
        ("分类统计", "StatisticsPage"),
        ("系统设置", "SettingsPage"),
    ]

    def __init__(self, gui_reg_ctrl=None):
        super().__init__()
        self.gui_reg_ctrl = gui_reg_ctrl
        self.setWindowTitle("机械臂多机控制端 - GUI-For-Controller-Part")
        self.resize(1280, 800)
        self.setMinimumSize(1100, 720)
        self._build_ui()
        self._wire_signals()
        self._load_style()
        self._init_status_timer()
        # 启动时加载刷新间隔配置
        self._apply_refresh_interval_from_config()
        # 启动时自动从配置加载模型
        self._auto_load_model_from_config()

    # ---------------- UI ----------------
    def _build_ui(self):
        # 中心
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶栏
        root.addWidget(self._build_top_bar())

        # 主体：侧栏 + 主区
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_side_bar())

        # 主区堆叠
        self.stack = QStackedWidget()
        self.stack.setObjectName("ContentArea")
        self.overview_page = OverviewPage()
        self.device_page = DevicePage(status_ctrl=self.overview_page.status_ctrl)
        self.monitor_page = MonitorPage(status_ctrl=self.overview_page.status_ctrl)
        self.task_page = TaskPage()
        self.statistics_page = StatisticsPage()
        self.settings_page = SettingsPage()
        for page in (self.overview_page, self.device_page,
                     self.monitor_page, self.task_page,
                     self.statistics_page, self.settings_page):
            self.stack.addWidget(page)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        # 状态栏
        self.setStatusBar(self._build_status_bar())

    def _build_top_bar(self) -> QWidget:
        top = QFrame()
        top.setObjectName("TopBar")
        layout = QHBoxLayout(top)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(16)

        # 标题
        title = QLabel("机械臂多机控制端")
        title.setObjectName("TitleLabel")
        layout.addWidget(title)
        layout.addStretch()

        return top

    def _build_side_bar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("SideBar")
        layout = QVBoxLayout(side)
        layout.setContentsMargins(0, 12, 0, 12)
        layout.setSpacing(2)

        # 导航按钮（checkable 互斥）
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
        # 默认选中第一个
        self.nav_buttons[0].setChecked(True)

        layout.addStretch()
        # 底部版本号
        version = QLabel("v1.0.0")
        version.setAlignment(Qt.AlignCenter)
        version.setStyleSheet("color: #45475a; font-size: 11px; padding: 8px;")
        layout.addWidget(version)
        return side

    def _build_status_bar(self) -> QStatusBar:
        sb = QStatusBar()
        sb.setObjectName("StatusBar")

        # GUI 连接状态指示器（左侧）
        self.connection_widget = ConnectionStatusWidget(self.gui_reg_ctrl)
        sb.addWidget(self.connection_widget)

        # 右侧信息
        self.lbl_ros = QLabel("● ROS 2: 未知")
        self.lbl_arm_count = QLabel("已发现: 0 台")
        self.lbl_pages = QLabel("当前页: 总览")
        self.lbl_time = QLabel("")
        for w in (self.lbl_ros, self.lbl_arm_count, self.lbl_pages, self.lbl_time):
            sb.addPermanentWidget(w)
        return sb

    def _load_style(self):
        """加载 QSS 主题"""
        mode = ThemeManager.current_mode()
        ThemeManager.apply(mode)

    # ---------------- 信号 ----------------
    def _wire_signals(self):
        # 设备页选中机械臂
        self.device_page.arm_selected.connect(self._on_arm_selected)
        # 设备详情 → 跳转实时监控
        self.device_page.monitor_requested.connect(self._on_monitor_requested)
        # 设置页检测器切换
        self.settings_page.detector_change_requested.connect(self._on_detector_change)
        # 设置页刷新间隔
        self.settings_page.refresh_interval_changed.connect(self._on_refresh_interval_changed)
        # 设置页退出
        self.settings_page.shutdown_requested.connect(self.close)

    # ---------------- 行为 ----------------
    def _switch_page(self, index: int):
        self.stack.setCurrentIndex(index)
        name = self.NAV_ITEMS[index][0]
        self.lbl_pages.setText(f"当前页: {name}")

    def _on_arm_selected(self, sn: str):
        """设备页选择某台机械臂 → 同步监控页"""
        name = self.device_page.arms_data.get(sn, {}).get("name", sn)
        idx = self.monitor_page.video_arm_combo.findText(name)
        if idx >= 0:
            self.monitor_page.video_arm_combo.setCurrentIndex(idx)

    def _on_monitor_requested(self, arm_name: str):
        """设备详情 → 跳转实时监控页，预选该机械臂"""
        # 切换到监控页
        for i, (name, _) in enumerate(self.NAV_ITEMS):
            if name == "实时监控":
                self._switch_page(i)
                self.nav_buttons[i].setChecked(True)
                break
        # 预选机械臂
        idx = self.monitor_page.video_arm_combo.findText(arm_name)
        if idx >= 0:
            self.monitor_page.video_arm_combo.setCurrentIndex(idx)

    def _refresh_all(self):
        """全局刷新：触发设备页重新拉取 → 同步各页机械臂列表"""
        self.device_page.refresh()
        arm_list = self.device_page.get_arm_list()
        self.monitor_page.set_arm_list(arm_list)
        self.task_page.set_arm_list(arm_list)
        self.statistics_page.set_arm_list(arm_list)
        # 状态栏
        self.lbl_arm_count.setText(f"已发现: {len(arm_list)} 台")

    def _on_detector_change(self, det_type: str, model_path: str):
        """设置页切换检测器 → 监控页"""
        self.monitor_page.set_detector(det_type, model_path)

    def _apply_refresh_interval_from_config(self):
        """启动时从 ~/.smartarm/gui_config.yml 读取刷新间隔"""
        gui_config_path = os.path.expanduser("~/.smartarm/gui_config.yml")
        try:
            if os.path.exists(gui_config_path):
                with open(gui_config_path, "r", encoding="utf-8") as f:
                    cfg = yaml.safe_load(f) or {}
                seconds = int(cfg.get("refresh_interval", 5))
                self._on_refresh_interval_changed(seconds)
        except Exception:
            pass

    def _on_refresh_interval_changed(self, seconds: int):
        """设置页修改刷新间隔 → 同步各数据页 + 主窗口自动刷新"""
        seconds = max(1, min(60, seconds))
        self.auto_refresh_timer.setInterval(seconds * 1000)
        self.device_page.set_refresh_interval(seconds)
        self.statistics_page.set_refresh_interval(seconds)

    def _auto_load_model_from_config(self):
        """启动时自动读取 ~/.smartarm/config.yml 并加载模型"""
        config_path = os.path.expanduser("~/.smartarm/config.yml")
        if not os.path.exists(config_path):
            return
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            return

        model_path = cfg.get("model_path") if isinstance(cfg, dict) else None
        if not isinstance(model_path, str) or not model_path:
            return

        # 解析路径
        model_path = os.path.expanduser(model_path)
        if not os.path.isabs(model_path):
            project_root = os.path.dirname(os.path.abspath(__file__))
            model_path = os.path.join(project_root, model_path)

        if not os.path.exists(model_path):
            QTimer.singleShot(500, lambda: QMessageBox.warning(
                self, "模型加载失败",
                f"模型文件不存在:\n{model_path}\n\n请在系统设置中重新配置。"
            ))
            return

        try:
            from interfaces.YOLO.predict_single_image import load_model as sdk_load_model
            from interfaces.YOLO.labels import try_load_labels_from_model_dir
            sdk_load_model(model_path)
            try_load_labels_from_model_dir(model_path)
            self.monitor_page.set_detector("yolo", model_path)
            self.settings_page._on_model_auto_loaded(model_path)
            print(f"[MainWindow] 启动时自动加载模型: {model_path}")
        except Exception as e:
            QTimer.singleShot(500, lambda err=str(e): QMessageBox.warning(
                self, "模型加载失败",
                f"ONNX 模型加载出错:\n{err}\n\n请在系统设置中检查模型路径。"
            ))

    def _init_status_timer(self):
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(2000)
        self.status_timer.timeout.connect(self._update_status_bar)
        self.status_timer.start()
        # 每 5 秒自动刷新设备列表（等同点击"刷新设备列表"）
        self.auto_refresh_timer = QTimer(self)
        self.auto_refresh_timer.setInterval(5000)
        self.auto_refresh_timer.timeout.connect(self._refresh_all)
        self.auto_refresh_timer.start()
        # 启动时自动刷新一次
        QTimer.singleShot(200, self._refresh_all)

    def _update_status_bar(self):
        from datetime import datetime
        self.lbl_time.setText(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        ros_connected = False
        if self.gui_reg_ctrl:
            try:
                ros_connected = self.gui_reg_ctrl.get_status().get("ros_connected", False)
            except Exception:
                pass
        if not ros_connected and hasattr(self.monitor_page, 'status_ctrl') and self.monitor_page.status_ctrl:
            ros_connected = True
        if ros_connected:
            self.lbl_ros.setText("● ROS 2: 已连接")
            self.lbl_ros.setStyleSheet("color: #a6e3a1;")
        else:
            self.lbl_ros.setText("● ROS 2: 未连接")
            self.lbl_ros.setStyleSheet("color: #f38ba8;")

    # ---------------- 关闭 ----------------
    def closeEvent(self, event):
        ret = QMessageBox.question(
            self, "退出", "确认退出？后台 ROS 2 线程将被清理。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if ret != QMessageBox.Yes:
            event.ignore()
            return
        self.auto_refresh_timer.stop()
        self.status_timer.stop()
        # 关闭各页
        for page in (self.overview_page, self.device_page, self.monitor_page, self.task_page, self.statistics_page):
            try:
                page.close()
            except Exception:
                pass
        # 关闭 GUI 注册控制器（发送注销报文 + 清理后台线程）
        if self.gui_reg_ctrl:
            try:
                self.gui_reg_ctrl.destroy()
            except Exception as e:
                print(f"[WARN] 关闭 GUI 注册控制器: {e}")
        # 关闭连接状态控件
        self.connection_widget.close()
        # 关闭图像控制器（最关键：避免僵尸线程）
        try:
            shutdown_all_image_controllers()
        except Exception as e:
            print(f"[WARN] 关闭图像控制器: {e}")
        event.accept()
