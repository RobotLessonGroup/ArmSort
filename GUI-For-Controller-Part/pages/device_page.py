"""
设备管理页

数据来源（双通道，自动降级）：
  1. 优选：ArmsListController 订阅 /registered_arms_list 话题 (TRANSIENT_LOCAL)
     - 注册中心每次变更实时推送，无需轮询
  2. 回退：get_registered_arms() 主动呼叫 /get_registered_arms 服务
     - 当话题订阅不可用时使用
"""
import json
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QDialog,
    QTextEdit, QFormLayout, QGroupBox, QFrame
)
from PyQt5.QtCore import Qt, pyqtSignal, QTimer
from PyQt5.QtGui import QFont

# 话题订阅（首选）
from interfaces.Communication.register_controller import ArmsListController
# 服务调用（回退）
from interfaces.Communication.register_controller import (
    get_registered_arms, get_machine_details, is_machine_online
)
# 实时机械臂状态（参考 MainPart planning_monitor_node.py /global_arm_status）
from interfaces.Communication.status_controller import GlobalStatusController


class DevicePage(QWidget):
    """设备管理：列出已注册机械臂、查看详情、设置当前机械臂"""

    arm_selected = pyqtSignal(str)       # 当用户选择某台机械臂时发出
    monitor_requested = pyqtSignal(str)  # 请求跳转到实时监控页 (arm_name)
    _topic_data_ready = pyqtSignal(dict)  # 内部：ROS 线程 → GUI 线程安全传递数据

    def __init__(self, parent=None):
        super().__init__(parent)
        self.arms_data: dict = {}
        self._arms_ctrl: ArmsListController = None
        self._status_ctrl: GlobalStatusController = None

        self._init_status_ctrl()
        self._build_ui()
        self._init_arms_controller()
        # 跨线程信号：ROS 线程回调 → GUI 线程更新表格
        self._topic_data_ready.connect(self._on_gui_thread_update)
        # 每 5 秒自动刷新设备列表 + 机械臂状态
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(5000)
        self._refresh_timer.timeout.connect(self.refresh)
        self._refresh_timer.start()

    def _init_status_ctrl(self):
        """初始化全局状态控制器（参考 MainPart planning_monitor_node.py）"""
        try:
            self._status_ctrl = GlobalStatusController()
        except Exception as e:
            print(f"[DevicePage] 状态控制器初始化失败: {e}")
            self._status_ctrl = None

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题
        layout.addWidget(self._make_label("设备管理", "page_header"))
        layout.addWidget(self._make_label(
            "已注册机械臂列表 · 话题 /registered_arms_list (TRANSIENT_LOCAL) 实时推送",
            "page_desc"))

        # 工具栏
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(24, 8, 24, 8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索 名称 / SN / IP")
        self.search_edit.setMaximumWidth(280)
        self.search_edit.textChanged.connect(self._on_search)
        self.refresh_btn = QPushButton("刷新列表")
        self.refresh_btn.setObjectName("PrimaryBtn")
        self.refresh_btn.clicked.connect(self.refresh)
        toolbar.addWidget(self.search_edit)
        toolbar.addStretch()
        toolbar.addWidget(self.refresh_btn)
        layout.addLayout(toolbar)

        # 表格
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["序列号 (SN)", "名称", "IP", "端口", "型号", "机械臂状态", "操作"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)  # 行高
        self.table.setMinimumHeight(500)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table, 1)

        # 空态提示
        self.empty_label = QLabel("未发现任何已注册机械臂\n请检查 ROS 2 注册中心服务是否启动")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet("color: #6c7086; font-size: 14px; padding: 40px;")
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

    def _make_label(self, text: str, role: str) -> QLabel:
        lbl = QLabel(text)
        if role == "page_header":
            lbl.setObjectName("PageHeader")
        else:
            lbl.setObjectName("PageDesc")
        return lbl

    # ---------------- 话题订阅 ----------------
    def _init_arms_controller(self):
        """初始化 /registered_arms_list 话题订阅（后台实时接收推送）"""
        try:
            self._arms_ctrl = ArmsListController(
                callback_on_update=self._on_topic_update
            )
            self._topic_ok = True
        except Exception as e:
            print(f"[DevicePage] ArmsListController 初始化失败，将使用服务回退: {e}")
            self._arms_ctrl = None
            self._topic_ok = False

        # 首次填充：优先从话题缓存读取，否则走服务
        QTimer.singleShot(300, self.refresh)

    def _on_topic_update(self, arms: dict):
        """话题推送回调（ROS 线程调用）→ 发射信号到 GUI 线程"""
        # 不在 ROS 线程中直接操作 Qt 控件，改为发射信号
        self._topic_data_ready.emit(arms)

    def _on_gui_thread_update(self, arms: dict):
        """GUI 线程中安全更新表格"""
        self.arms_data = arms
        self._populate_table()

    # ---------------- 数据刷新 ----------------
    def refresh(self):
        """
        刷新列表：
          1. 优先从话题缓存读取 (ArmsListController)
          2. 回退到服务调用 (get_registered_arms)
        """
        if self._arms_ctrl:
            cached = self._arms_ctrl.get_cached_arms()
            if cached:
                self.arms_data = cached
                self._populate_table()
                return

        # 回退：通过 /get_registered_arms 服务拉取
        try:
            self.arms_data = get_registered_arms(timeout_sec=2.0)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法连接注册中心: {e}")
            self.arms_data = {}
        self._populate_table()

    def _populate_table(self):
        """根据 self.arms_data 填充表格"""
        self.table.setRowCount(0)
        for sn, info in self.arms_data.items():
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(sn))
            self.table.setItem(row, 1, QTableWidgetItem(info.get("name", "-")))
            self.table.setItem(row, 2, QTableWidgetItem(info.get("ip", "-")))
            self.table.setItem(row, 3, QTableWidgetItem(str(info.get("port", "-"))))
            self.table.setItem(row, 4, QTableWidgetItem(
                info.get("model")
                or info.get("types_of_robotic_arms", "-")
            ))

            # 机械臂状态：优先从 GlobalStatusController 获取实时 arm_status，
            # 参考 MainPart planning_monitor_node.py /global_arm_status
            arm_name = info.get("name", "")
            status_text = "未知"
            status_color = Qt.gray

            if self._status_ctrl and arm_name:
                st = self._status_ctrl.get_arm_status(arm_name)
                arm_status = st.get("arm_status", "")
                conn = st.get("connection", "OFFLINE")
                if arm_status:
                    # 检测急停 Stop 状态（参考 MainPart status_node: "Stop"）
                    if arm_status.strip().lower() in ("stop", "stopped"):
                        status_text = "⛔ 急停 (STOP)"
                        status_color = Qt.red
                    else:
                        status_text = arm_status
                        status_color = Qt.green if conn == "AVAILABLE" else Qt.gray
                else:
                    # arm_status 为空时回退到 connection
                    status_text = conn
                    status_color = Qt.green if conn == "AVAILABLE" else Qt.gray
            else:
                # 无状态控制器时回退：用注册列表的 status 字段
                reg_status = info.get("status", "")
                if reg_status == "online":
                    status_text = "● 在线"
                    status_color = Qt.green
                elif reg_status == "offline":
                    status_text = "○ 离线"
                    status_color = Qt.gray

            status_item = QTableWidgetItem(status_text)
            status_item.setForeground(status_color)
            self.table.setItem(row, 5, status_item)

            # 操作按钮
            btn_widget = QWidget()
            btn_layout = QHBoxLayout(btn_widget)
            btn_layout.setContentsMargins(4, 2, 4, 2)
            btn_detail = QPushButton("详情")
            btn_detail.clicked.connect(lambda _, s=sn: self._show_detail(s))
            btn_select = QPushButton("选中")
            btn_select.setObjectName("PrimaryBtn")
            btn_select.clicked.connect(lambda _, s=sn: self._select_arm(s))
            btn_layout.addWidget(btn_detail)
            btn_layout.addWidget(btn_select)
            btn_layout.addStretch()
            self.table.setCellWidget(row, 6, btn_widget)

        # 空态
        self.empty_label.setVisible(len(self.arms_data) == 0)
        self.table.setVisible(len(self.arms_data) > 0)

    # ---------------- 操作 ----------------
    def _show_detail(self, sn: str):
        """详情弹窗 - 优先从缓存读取，回退到服务调用"""
        details = self.arms_data.get(sn, {})
        if not details:
            details = get_machine_details(sn)
        if not details:
            QMessageBox.warning(self, "提示", f"未找到 {sn} 的详情")
            return

        arm_name = details.get("name", sn)

        dialog = QDialog(self)
        dialog.setWindowTitle(f"机械臂详情 - {sn}")
        dialog.setMinimumWidth(440)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 20, 24, 20)

        # ---- 基本信息 ----
        info_group = QGroupBox("基本信息")
        info_form = QFormLayout(info_group)
        info_form.setSpacing(10)

        fields = [
            ("名称", "name"),
            ("序列号", None),  # None = use sn directly
            ("生产日期", "production_date"),
            ("型号", "types_of_robotic_arms"),
            ("IP", "ip"),
            ("端口", "port"),
        ]
        for label, key in fields:
            if key is None:
                value = sn
            else:
                value = details.get(key, "-")
                if value is None:
                    value = "-"
            info_form.addRow(f"{label}:", QLabel(str(value)))

        # 机械臂状态：优先从 GlobalStatusController 获取实时 arm_status
        status_text = str(details.get("status", "-"))
        status_label_widget = QLabel(status_text)
        if self._status_ctrl and arm_name:
            st = self._status_ctrl.get_arm_status(arm_name)
            arm_status = st.get("arm_status", "")
            conn = st.get("connection", "OFFLINE")
            if arm_status:
                if arm_status.strip().lower() in ("stop", "stopped"):
                    status_label_widget.setText("⛔ 急停 (STOP)")
                    status_label_widget.setStyleSheet("color: #f38ba8; font-weight: 700;")
                else:
                    status_label_widget.setText(arm_status)
                    if conn == "AVAILABLE":
                        status_label_widget.setStyleSheet("color: #a6e3a1; font-weight: 600;")
                    else:
                        status_label_widget.setStyleSheet("color: #6c7086; font-weight: 600;")
            else:
                if conn == "AVAILABLE":
                    status_label_widget.setText("AVAILABLE")
                    status_label_widget.setStyleSheet("color: #a6e3a1; font-weight: 600;")
                else:
                    status_label_widget.setText(conn)
                    status_label_widget.setStyleSheet("color: #6c7086; font-weight: 600;")
        else:
            # 回退：用注册列表的 status
            if status_text == "online":
                status_label_widget.setText("● 在线")
                status_label_widget.setStyleSheet("color: #a6e3a1; font-weight: 600;")
            elif status_text == "offline":
                status_label_widget.setText("○ 离线")
                status_label_widget.setStyleSheet("color: #6c7086; font-weight: 600;")
        info_form.addRow("机械臂状态:", status_label_widget)

        layout.addWidget(info_group)

        # ---- 分隔线 ----
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("background: #313244; max-height: 1px;")
        layout.addWidget(sep)

        # ---- 紧急控制 ----
        ctrl_group = QGroupBox("紧急控制")
        ctrl_layout = QHBoxLayout(ctrl_group)
        ctrl_layout.setSpacing(16)
        ctrl_layout.setContentsMargins(8, 8, 8, 8)

        estop_btn = QPushButton("🛑 急停")
        estop_btn.setObjectName("DangerBtn")
        estop_btn.setMinimumHeight(44)
        estop_btn.setToolTip(
            f"向 {arm_name} 发送急停(STOP)指令\n"
            f"发布到 /{arm_name}/arm_status_control\n"
            f"⚠ 需 MainPart status_mapping 新增 STOP 映射"
        )
        estop_btn.clicked.connect(lambda: self._emergency_stop(arm_name, dialog))

        release_btn = QPushButton("✅ 解除急停")
        release_btn.setObjectName("PrimaryBtn")
        release_btn.setMinimumHeight(44)
        release_btn.setToolTip(
            f"解除 {arm_name} 的急停状态\n"
            f"发布 AVAILABLE 到 /{arm_name}/arm_status_control"
        )
        release_btn.clicked.connect(lambda: self._release_emergency_stop(arm_name, dialog))

        ctrl_layout.addWidget(estop_btn)
        ctrl_layout.addWidget(release_btn)
        layout.addWidget(ctrl_group)

        # 查看实时监控按钮
        monitor_btn = QPushButton("📹 查看实时监控")
        monitor_btn.setObjectName("PrimaryBtn")
        monitor_btn.setMinimumHeight(40)
        monitor_btn.clicked.connect(lambda: self._goto_monitor(arm_name, dialog))
        layout.addWidget(monitor_btn)

        # 关闭按钮
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn)

        dialog.exec_()

    # ═══════════════════════════════════════════════════════════════
    # 急停 / 解除急停
    #
    # 急停发送 "STOP" 到 /{arm_name}/arm_status_control。
    # MainPart status_node.py 已支持: "STOP"/"Stop"/"6" → Stop
    # Coordinator 收到 STOP 后会清空任务队列并重置状态机。
    # ═══════════════════════════════════════════════════════════════
    def _emergency_stop(self, arm_name: str, parent_dialog: QDialog = None):
        """急停：发布 STOP 到 /{arm_name}/arm_status_control，立即中断所有动作"""
        self._publish_arm_status_control(arm_name, "STOP", "急停")
        QMessageBox.information(
            parent_dialog or self, "急停",
            f"已向 {arm_name} 发送急停指令。\n机械臂状态将被设为 STOP，动作立即中断。"
        )

    def _release_emergency_stop(self, arm_name: str, parent_dialog: QDialog = None):
        """解除急停：发布 "1" (AVAILABLE) 到 /{arm_name}/arm_status_control"""
        self._publish_arm_status_control(arm_name, "1", "解除急停")
        QMessageBox.information(
            parent_dialog or self, "解除急停",
            f"已向 {arm_name} 发送解除急停指令。\n机械臂状态将被恢复为 AVAILABLE。"
        )

    def _publish_arm_status_control(self, arm_name: str, code: str, action_name: str):
        """
        向 /{arm_name}/arm_status_control 话题发布状态码。
        参考 MainPart arm_driver/status_node.py status_mapping:
          "1" -> AVAILABLE, "2" -> OFFLINE, "3" -> MAINTENANCE,
          "4" -> RECOVERY, "5" -> BUSY
        急停使用 "STOP" 字符串，需要 MainPart status_mapping 中新增 "STOP": "STOP" 条目。
        """
        import rclpy
        from rclpy.node import Node
        from std_msgs.msg import String

        need_shutdown = False
        if not rclpy.ok():
            rclpy.init()
            need_shutdown = True

        try:
            temp_node = Node('gui_emergency_control')
            topic = f'/{arm_name}/arm_status_control'
            pub = temp_node.create_publisher(String, topic, 10)

            import time
            time.sleep(0.3)  # 等待 DDS 发现

            msg = String()
            msg.data = code
            pub.publish(msg)
            temp_node.get_logger().info(
                f"[{action_name}] 已发布状态码 {code} -> {topic}"
            )
            print(f"[DevicePage] {action_name}: {arm_name} -> {topic} (code={code})")

            # 再给一点时间确保消息发出
            time.sleep(0.2)
            temp_node.destroy_node()
        except Exception as e:
            print(f"[DevicePage] {action_name} 失败: {e}")
            raise
        finally:
            if need_shutdown:
                rclpy.shutdown()

    def _goto_monitor(self, arm_name: str, dialog: QDialog):
        """跳转到实时监控页"""
        dialog.accept()
        self.monitor_requested.emit(arm_name)

    def _select_arm(self, sn: str):
        """选择机械臂，通知主窗口切换"""
        self.arm_selected.emit(sn)

    def _on_search(self, text: str):
        """搜索过滤"""
        text = text.lower()
        for row in range(self.table.rowCount()):
            visible = False
            for col in range(5):
                item = self.table.item(row, col)
                if item and text in item.text().lower():
                    visible = True
                    break
            self.table.setRowHidden(row, not visible)

    def set_refresh_interval(self, seconds: int):
        """供主窗口调用：动态修改刷新间隔"""
        self._refresh_timer.setInterval(seconds * 1000)

    def get_arm_list(self) -> list:
        """返回当前已知机械臂名称列表（供其他页/顶栏使用）"""
        return [info.get("name", sn) for sn, info in self.arms_data.items()]

    def close(self):
        """清理话题订阅资源"""
        self._refresh_timer.stop()
        if self._arms_ctrl:
            try:
                self._arms_ctrl.destroy()
            except Exception:
                pass
        if self._status_ctrl:
            try:
                self._status_ctrl.destroy()
            except Exception:
                pass
