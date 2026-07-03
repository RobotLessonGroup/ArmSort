# demo2.py
import sys
import threading
import rclpy
from rclpy.node import Node
from std_msgs.msg import String

# 导入 PyQt5 相关组件
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QGroupBox
from PyQt5.QtCore import pyqtSignal, QObject

# 导入底层硬件配置获取函数，用于确定本机绑定的机械臂 ID
from SystemConfig.arm_info import get_arm_info

# 导入上一阶段定义好的状态管理器接口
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
        
        # 1. 动态获取本机绑定的机械臂 ID（实现只能修改自己状态的核心）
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
    PyQt5 主界面窗口类（锁定本机专属设备，无下拉框）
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

    def init_ui(self):
        self.setWindowTitle(f"机械臂状态控制终端 - {self.arm_id}")
        self.resize(400, 220)
        
        main_layout = QVBoxLayout()
        
        # 1. 状态控制区域 (去除了 QComboBox 下拉框，仅允许操作本机 arm_id)
        control_group = QGroupBox("控制面板")
        control_layout = QVBoxLayout()
        
        # 明确显示当前控制被锁定的目标设备
        info_label = QLabel(f"当前控制目标: <b><font color='blue'>{self.arm_id}</font></b> (已锁定本机)")
        info_label.setStyleSheet("font-size: 13px;")
        control_layout.addWidget(info_label)
        
        btn_layout = QHBoxLayout()
        self.btn_online = QPushButton("ONLINE (1)")
        self.btn_offline = QPushButton("OFFLINE (2)")
        self.btn_maintain = QPushButton("MAINTENANCE (3)")
        self.btn_recovery = QPushButton("RECOVERY (4)")
        
        btn_layout.addWidget(self.btn_online)
        btn_layout.addWidget(self.btn_offline)
        btn_layout.addWidget(self.btn_maintain)
        btn_layout.addWidget(self.btn_recovery)
        control_layout.addLayout(btn_layout)
        
        control_group.setLayout(control_layout)
        main_layout.addWidget(control_group)
        
        # 2. 状态反馈监视区域 (仅实时展示本机机械臂的状态)
        monitor_group = QGroupBox("状态实时监视器")
        monitor_layout = QHBoxLayout()
        
        monitor_layout.addWidget(QLabel("当前运行状态:"))
        self.status_label = QLabel("OFFLINE")
        self.status_label.setStyleSheet("font-weight: bold; color: gray; font-size: 14px;")
        monitor_layout.addWidget(self.status_label)
        
        monitor_group.setLayout(monitor_layout)
        main_layout.addWidget(monitor_group)
        
        self.setLayout(main_layout)
        
        # 3. 按钮点击事件，调用 status_manager 接口向本机专属 Topic 发送控制指令
        self.btn_online.clicked.connect(lambda: self.send_status("1"))
        self.btn_offline.clicked.connect(lambda: self.send_status("2"))
        self.btn_maintain.clicked.connect(lambda: self.send_status("3"))
        self.btn_recovery.clicked.connect(lambda: self.send_status("4"))

    def send_status(self, status_code):
        # 严格限制：只能向本机的 arm_id 写入状态
        self.status_manager.change_status(self.arm_id, status_code)

    def update_status_label(self, arm_id, status_str):
        """
        跨线程安全地更新 GUI 界面对应的状态标签
        """
        if arm_id == self.arm_id:
            self.status_label.setText(status_str)
            # 根据状态设置不同的样式颜色
            if status_str == "ONLINE":
                self.status_label.setStyleSheet("font-weight: bold; color: green; font-size: 14px;")
            elif status_str == "MAINTENANCE":
                self.status_label.setStyleSheet("font-weight: bold; color: orange; font-size: 14px;")
            elif status_str == "RECOVERY":
                self.status_label.setStyleSheet("font-weight: bold; color: blue; font-size: 14px;")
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