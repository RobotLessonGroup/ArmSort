# demo2.py
import sys
import threading
import rclpy
from rclpy.node import Node
from std_msgs.msg import String

# 导入 PyQt5 相关组件
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QLabel, QGroupBox
from PyQt5.QtCore import pyqtSignal, QObject

# 导入您在上一阶段定义好的状态管理器接口
from SystemStatus.status_manager import StatusManager


class RosBridge(QObject):
    """
    桥接类：定义自定义信号，用于在 ROS2 后台接收线程与 PyQt5 主界面线程之间安全地传递状态数据。
    """
    status_received = pyqtSignal(str, str)  # 信号参数：arm_id, status_str


class GuiNode(Node):
    """
    GUI 专用的 ROS 2 节点，用于订阅机械臂实时状态汇报并桥接回界面。
    """
    def __init__(self, bridge):
        super().__init__('gui_control_node')
        self.bridge = bridge
        self.subs = {}
        
        # 预设需要监视状态的设备列表（支持多设备扩展）
        self.arm_ids = ['Arm_A', 'Arm_B']
        
        # 动态为每台设备订阅其状态 Topic (/{arm_id}/arm_status)
        for arm_id in self.arm_ids:
            self.subs[arm_id] = self.create_subscription(
                String,
                f'/{arm_id}/arm_status',
                lambda msg, aid=arm_id: self.status_callback(msg, aid),
                10
            )

    def status_callback(self, msg, arm_id):
        # 触发 Qt 信号，通知 GUI 界面跨线程安全更新
        self.bridge.status_received.emit(arm_id, msg.data)


class ArmControlGUI(QWidget):
    """
    PyQt5 主界面窗口类
    """
    def __init__(self, node, bridge):
        super().__init__()
        self.node = node
        self.bridge = bridge
        
        # 实例化状态管理器，直接使用传入的 ROS 2 节点
        self.status_manager = StatusManager(self.node)
        
        # 初始化 UI
        self.init_ui()
        
        # 关联桥接信号的回调函数
        self.bridge.status_received.connect(self.update_status_label)

    def init_ui(self):
        self.setWindowTitle("机械臂多设备状态控制终端 (GUI)")
        self.resize(450, 300)
        
        main_layout = QVBoxLayout()
        
        # 1. 状态控制区域 (向 status_node 写入新状态)
        control_group = QGroupBox("控制面板")
        control_layout = QVBoxLayout()
        
        select_layout = QHBoxLayout()
        select_layout.addWidget(QLabel("选择控制设备:"))
        self.arm_selector = QComboBox()
        self.arm_selector.addItems(['Arm_A', 'Arm_B'])
        select_layout.addWidget(self.arm_selector)
        control_layout.addLayout(select_layout)
        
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
        
        # 2. 状态反馈监视区域 (实时订阅底层 status_node 汇报的状态并展示)
        monitor_group = QGroupBox("状态实时监视器")
        monitor_layout = QVBoxLayout()
        
        self.labels = {}
        for arm_id in ['Arm_A', 'Arm_B']:
            row_layout = QHBoxLayout()
            row_layout.addWidget(QLabel(f"{arm_id} 当前状态:"))
            self.labels[arm_id] = QLabel("OFFLINE")
            self.labels[arm_id].setStyleSheet("font-weight: bold; color: gray;")
            row_layout.addWidget(self.labels[arm_id])
            monitor_layout.addLayout(row_layout)
            
        monitor_group.setLayout(monitor_layout)
        main_layout.addWidget(monitor_group)
        
        self.setLayout(main_layout)
        
        # 3. 按钮点击事件，调用 status_manager 接口发送状态控制指令
        self.btn_online.clicked.connect(lambda: self.send_status("1"))
        self.btn_offline.clicked.connect(lambda: self.send_status("2"))
        self.btn_maintain.clicked.connect(lambda: self.send_status("3"))
        self.btn_recovery.clicked.connect(lambda: self.send_status("4"))

    def send_status(self, status_code):
        selected_arm = self.arm_selector.currentText()
        # 通过状态管理器向 /{arm_id}/arm_status_control 发布消息
        self.status_manager.change_status(selected_arm, status_code)

    def update_status_label(self, arm_id, status_str):
        """
        跨线程安全地更新 GUI 界面对应的状态标签
        """
        if arm_id in self.labels:
            self.labels[arm_id].setText(status_str)
            # 根据状态设置不同的样式颜色
            if status_str == "ONLINE":
                self.labels[arm_id].setStyleSheet("font-weight: bold; color: green;")
            elif status_str == "MAINTENANCE":
                self.labels[arm_id].setStyleSheet("font-weight: bold; color: orange;")
            elif status_str == "RECOVERY":
                self.labels[arm_id].setStyleSheet("font-weight: bold; color: blue;")
            else:  # OFFLINE
                self.labels[arm_id].setStyleSheet("font-weight: bold; color: red;")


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