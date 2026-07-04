# gui_app.py
import sys
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel, QTextEdit, QPushButton
from PyQt5.QtCore import QTimer
# 导入刚写好的 status_controller 接口文件
from Communication.status_controller import GlobalStatusController

class RobotMonitorGui(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("机械臂多机实时监控端")
        self.resize(500, 400)

        # 1. 初始化我们封装好的 ROS 2 聚合状态控制器（长连接后台默默更新）
        self.status_ctrl = GlobalStatusController()

        # 2. 绘制简易 PyQt 界面布局
        self.layout = QVBoxLayout()
        self.label_title = QLabel("📡 机械臂实时状态监控（每 500ms 刷新）", self)
        self.label_arm_a_status = QLabel("Arm_A 连接状态: 未知", self)
        self.text_global_view = QTextEdit(self)
        self.text_global_view.setReadOnly(True)
        self.btn_exit = QPushButton("退出监控", self)

        self.layout.addWidget(self.label_title)
        self.layout.addWidget(self.label_arm_a_status)
        self.layout.addWidget(self.text_global_view)
        self.layout.addWidget(self.btn_exit)
        self.setLayout(self.layout)

        self.btn_exit.clicked.connect(self.close)

        # 3. 开启 Qt 定时器：轮询 ROS2 聚合数据（完美避开跨线程渲染导致闪退的 Qt 经典问题）
        self.timer = QTimer(self)
        self.timer.setInterval(500)  # 每 500 毫秒（2Hz）触发一次刷新
        self.timer.timeout.connect(self.update_gui_elements)
        self.timer.start()

    def update_gui_elements(self):
        """
        定时器触发函数：从控制器获取最新数据并刷新 UI 控件
        """
        # A. 极速调取所有在线设备的数据字典
        all_data = self.status_ctrl.get_all_statuses()
        
        # 刷新全局大文本框
        import json
        self.text_global_view.setPlainText(json.dumps(all_data, indent=4, ensure_ascii=False))

        # B. 极速调取并刷新单台设备 (Arm_A) 的小状态标签
        if self.status_ctrl.is_arm_online("Arm_A"):
            arm_a = self.status_ctrl.get_arm_status("Arm_A")
            self.label_arm_a_status.setText(
                f"Arm_A 连接状态: ONLINE (标志数据: {arm_a.get('conn_flag')}) | "
                f"工作状态: {arm_a.get('arm_status')}"
            )
        else:
            self.label_arm_a_status.setText("Arm_A 连接状态: 🔴 离线或未注册")

    def closeEvent(self, event):
        """
        GUI 被关闭时触发：安全销毁后台 ROS 监听线程，防止后台僵尸进程不退出
        """
        print("正在安全释放 ROS 2 后台监听线程...")
        self.timer.stop()
        self.status_ctrl.destroy()
        event.accept()

def main():
    app = QApplication(sys.argv)
    gui = RobotMonitorGui()
    gui.show()
    sys.exit(app.exec_())

if __name__ == '__main__':
    main()