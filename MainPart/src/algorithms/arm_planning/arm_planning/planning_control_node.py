import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import sys
import threading

class PlanningControlNode(Node):
    def __init__(self):
        super().__init__('planning_control_node')
        
        # 1. 创建发布者，向 'chatter' 话题发送控制字符指令
        self.publisher = self.create_publisher(String, 'chatter', 10)

        # 2. 声明参数 use_keyboard，默认值为 True（即手动键盘控制模式）
        self.declare_parameter('use_keyboard', True)
        self.use_keyboard = self.get_parameter('use_keyboard').get_parameter_value().bool_value

        # 3. 根据不同的启动方式，切换不同的运行状态
        if self.use_keyboard:
            self.get_logger().info('检测到【手动模式】：启动终端键盘控制。')
            # 开启独立的后台线程用于读取终端用户输入
            self.input_thread = threading.Thread(target=self.user_input_loop)
            self.input_thread.daemon = True
            self.input_thread.start()
        else:
            self.get_logger().info('检测到由 arm_bringup 启动：切换为【接收/转发模式】。')
            # =========================================================================
            # 订阅来自 arm_bringup 中专有控制代码发布的话题
            # （这里暂定话题名为 '/upper_control_cmd'，您可以根据您专门控制代码实际发布的话题名进行修改）
            # =========================================================================
            self.auto_sub = self.create_subscription(
                String,
                '/upper_control_cmd', 
                self.upper_control_callback,
                10
            )

    def user_input_loop(self):
        """
        手动键盘模式：等待用户在终端输入
        """
        print("\n================== 机械臂控制指令终端 ==================")
        print("指令说明:")
        print("  - 'init'  : 恢复初始状态")
        print("  - 'bow'   : 执行鞠躬动作")
        print("  - '0'     : 预备状态并松开爪子")
        print("  - '1'~'4' : 抓起位置 1 ~ 4 的物体")
        print("  - '5'~'8' : 放置在位置 5 ~ 8")
        print("  - 'exit'  : 退出程序")
        print("======================================================")

        while rclpy.ok():
            try:
                user_cmd = input("\n请输入控制指令 >> ").strip()
                if user_cmd == 'exit':
                    print("正在关闭上层控制端...")
                    rclpy.shutdown()
                    sys.exit(0)
                
                if user_cmd:
                    self.send_command(user_cmd)
            except (KeyboardInterrupt, SystemExit):
                break

    def upper_control_callback(self, msg):
        """
        接收来自 arm_bringup 专有控制代码发来的控制信息，并转发到 chatter 话题
        """
        self.get_logger().info(f'【接收模式】收到来自 arm_bringup 专有控制代码的指令: "{msg.data}"')
        
        # 将接收到的控制信息转发至 chatter
        self.send_command(msg.data)

    def send_command(self, cmd_string):
        """
        发送 String 话题消息的公共函数
        """
        msg = String()
        msg.data = cmd_string
        self.publisher.publish(msg)
        self.get_logger().info(f'已向局域网广播指令: "{cmd_string}"')


def main(args=None):
    rclpy.init(args=args)
    node = PlanningControlNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        rclpy.shutdown()

if __name__ == '__main__':
    main()