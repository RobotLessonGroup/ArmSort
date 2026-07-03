import sys
import threading
import rclpy
from rclpy.node import Node
from std_msgs.msg import String

# 导入 PyQt5 相关组件
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QGroupBox
from PyQt5.QtCore import pyqtSignal, QObject, QTimer  # 引入 QTimer 用于延时初始化查询

# 导入底层硬件配置获取函数，用于确定本机绑定的机械臂 ID
from SystemConfig.arm_info import get_arm_info

# 导入包含服务获取接口的状态管理器
from SystemStatus.status_manager import StatusManager


class RosBridge(QObject):
    """
    桥接类：定义自定义信号，用于在 ROS2 后台接收线程与 PyQt5 主界面线程之间安全地传递状态数据。
    """
    status_received = pyqtSignal(str, str)  # 信号参数：arm_id, status_str


class GuiNode(Node):
    """
    GUI 专用的 ROS 2 节点，自动获取本机机械臂 ID，仅订阅并控制自身状态。
    """
    def __init__(self, bridge):
        super().__init__('gui_control_node')
        self.bridge = bridge
        
        # 1. 动态获取本机绑定的机械臂 ID
        self.arm_id = 'Arm_A'  # 默认备用值
        try:
            info = get_arm_info()
            if isinstance(info, dict) and 'normal' in info:
                normal = info.get('normal', {})
                self.arm_id = normal.get('name', 'Arm_A')
        except Exception as e:
            self.get_logger().error(f"无法读取本地机械臂配置，默认使用 Arm_A: {e}")
            
        self.get_logger().info(f"已锁定本机控制设备为: [{self.arm_id}]")
        
        # 2. 仅订阅属于自己的状态 Topic (/{arm_id}/arm_status)
        self.sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status',
            self.status_callback,
            10
        )

    def status_callback(self, msg):
        # 触发 Qt 信号，通知 GUI 界面跨线程安全更新
        self.bridge.status_received.emit(self.arm_id, msg.data)


class ArmControlGUI(QWidget):
    """
    PyQt5 主界面窗口类
    """
    def __init__(self, node, bridge):
        super().__init__()
        self.node = node
        self.bridge = bridge
        
        # 获取本节点的专属 arm_id
        self.arm_id = self.node.arm_id
        
        # 实例化状态管理器，直接使用传入的 ROS 2 节点
        self.status_manager = StatusManager(self.node)
        
        # 初始化 UI
        self.init_ui()
        
        # 关联桥接信号的回调函数
        self.bridge.status_received.connect(self.update_status_label)

        # 启动延时单次定时器：窗口完全显示 500ms 后，主动通过服务获取一次当前的初始状态
        QTimer.singleShot(500, self.query_status)

    def init_ui(self):
        self.setWindowTitle(f"机械臂状态控制终端 - {self.arm_id}")
        self.resize(400, 240)
        
        main_layout = QVBoxLayout()
        
        # 1. 状态控制区域
        control_group = QGroupBox("控制面板")
        control_layout = QVBoxLayout()
        
        # 明确显示当前控制被锁定的目标设备
        info_label = QLabel(f"当前控制目标: <b><font color='blue'>{self.arm_id}</font></b> (已锁定本机)")
        info_label.setStyleSheet("font-size: 13px;")
        control_layout.addWidget(info_label)
        
        btn_layout = QHBoxLayout()
        self.btn_AVAILABLE = QPushButton("AVAILABLE (1)")
        self.btn_offline = QPushButton("OFFLINE (2)")
        self.btn_maintain = QPushButton("MAINTENANCE (3)")
        self.btn_recovery = QPushButton("RECOVERY (4)")
        
        btn_layout.addWidget(self.btn_AVAILABLE)
        btn_layout.addWidget(self.btn_offline)
        btn_layout.addWidget(self.btn_maintain)
        btn_layout.addWidget(self.btn_recovery)
        control_layout.addLayout(btn_layout)
        
        control_group.setLayout(control_layout)
        main_layout.addWidget(control_group)
        
        # 2. 状态反馈监视区域（增加“刷新状态”按钮）
        monitor_group = QGroupBox("状态实时监视器")
        monitor_layout = QHBoxLayout()
        
        monitor_layout.addWidget(QLabel("当前运行状态:"))
        self.status_label = QLabel("OFFLINE")
        self.status_label.setStyleSheet("font-weight: bold; color: gray; font-size: 14px;")
        monitor_layout.addWidget(self.status_label)
        
        # 弹性空间占位，使按钮靠右靠拢
        monitor_layout.addStretch()
        
        # 新增：手动获取状态按钮，显式地利用服务进行单次同步查询
        self.btn_refresh = QPushButton("刷新状态")
        self.btn_refresh.setFixedWidth(80)
        self.btn_refresh.setStyleSheet("background-color: #f0f0f0; border-radius: 3px;")
        monitor_layout.addWidget(self.btn_refresh)
        
        monitor_group.setLayout(monitor_layout)
        main_layout.addWidget(monitor_group)
        
        self.setLayout(main_layout)
        
        # 3. 按钮点击事件
        self.btn_AVAILABLE.clicked.connect(lambda: self.send_status("1"))
        self.btn_offline.clicked.connect(lambda: self.send_status("2"))
        self.btn_maintain.clicked.connect(lambda: self.send_status("3"))
        self.btn_recovery.clicked.connect(lambda: self.send_status("4"))
        
        # 新增：绑定刷新状态服务的回调
        self.btn_refresh.clicked.connect(self.query_status)

    def send_status(self, status_code):
        # 只能向本机的 arm_id 写入状态
        self.status_manager.change_status(self.arm_id, status_code)

    def query_status(self):
        """
        通过后台独立线程主动调用状态获取服务，避免网络阻塞导致 PyQt 界面卡顿。
        """
        # 禁用刷新按钮，防止用户连续快速点击造成并发冲突
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("获取中...")
        threading.Thread(target=self._query_status_worker, daemon=True).start()

    def _query_status_worker(self):
        """
        后台服务调用线程体。
        """
        try:
            # 主动调用新增加的服务接口查询状态
            status = self.status_manager.get_status(self.arm_id, timeout_sec=0.5)
            if status:
                # 跨线程安全地通过 RosBridge 信号将状态回传给主 UI 线程进行更新
                self.bridge.status_received.emit(self.arm_id, status)
            else:
                self.node.get_logger().warn(f"主动获取设备 [{self.arm_id}] 状态服务超时或失败")
        except Exception as e:
            self.node.get_logger().error(f"主动状态查询发生异常: {e}")
        finally:
            # 恢复按钮状态（由于涉及 UI 控件修改，需确保线程安全性，在 PyQt 中可直接调用）
            self.btn_refresh.setEnabled(True)
            self.btn_refresh.setText("刷新状态")

    def update_status_label(self, arm_id, status_str):
        """
        跨线程安全地更新 GUI 界面对应的状态标签（兼容隐藏状态 BUSY 和标准代号的双重解析）
        """
        if arm_id == self.arm_id:
            # 1. 通过 StatusManager 公开接口动态“获取”包含隐藏状态的完整映射表
            try:
                codes = self.status_manager.get_valid_codes(include_hidden=True)
                statuses = self.status_manager.get_valid_statuses(include_hidden=True)
                status_map = dict(zip(codes, statuses))
            except Exception as e:
                status_map = self.status_manager.status_mapping
                self.node.get_logger().error(f"获取状态映射表失败: {e}")

            # 2. 解析获取到的状态（支持代码 "5" 或字符 "BUSY"）
            resolved_status = status_str
            if status_str in status_map:
                resolved_status = status_map[status_str]

            # 更新界面文本
            self.status_label.setText(resolved_status)
            
            # 3. 根据状态设置对应的样式颜色
            if resolved_status == "AVAILABLE":
                self.status_label.setStyleSheet("font-weight: bold; color: green; font-size: 14px;")
            elif resolved_status == "MAINTENANCE":
                self.status_label.setStyleSheet("font-weight: bold; color: orange; font-size: 14px;")
            elif resolved_status == "RECOVERY":
                self.status_label.setStyleSheet("font-weight: bold; color: blue; font-size: 14px;")
            elif resolved_status == "BUSY":
                # 动态获取到的 BUSY 状态渲染为紫色
                self.status_label.setStyleSheet("font-weight: bold; color: purple; font-size: 14px;")
            else:  # OFFLINE
                self.status_label.setStyleSheet("font-weight: bold; color: red; font-size: 14px;")


def main():
    # 1. 初始化 rclpy
    rclpy.init()
    
    # 2. 创建用于跨线程信号传递的桥接器
    bridge = RosBridge()
    
    # 3. 创建 GUI ROS 节点
    node = GuiNode(bridge)
    
    # 4. 在独立线程中 spin ROS2 节点，保证数据接收不卡顿
    ros_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    ros_thread.start()
    
    # 5. 启动 PyQt5 应用程序
    app = QApplication(sys.argv)
    gui = ArmControlGUI(node, bridge)
    gui.show()
    
    # 6. 等待窗口退出
    exit_code = app.exec_()
    
    # 7. 回收与清理
    node.destroy_node()
    rclpy.shutdown()
    sys.exit(exit_code)


if __name__ == '__main__':
    main()