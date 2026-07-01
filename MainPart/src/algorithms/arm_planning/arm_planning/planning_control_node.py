import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from rclpy.action import ActionClient  # 导入 Action 客户端库
import sys
import threading

# 导入编译好的整型 Action 接口
# 注意：如果你的接口功能包不叫 arm_interfaces，请修改为对应的名字
from arm_interfaces.action import ArmCommand 

# 定义字符串指令到整型指令码的映射关系
CMD_MAPPING = {
    "0": 0,
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
    "7": 7,
    "8": 8,
    "init": 9,
    "bow": 10
}

class PlanningControlNode(Node):
    def __init__(self):
        super().__init__('planning_control_node')
        
        # 1. 创建 Action 客户端，替换原先的 String 话题发布者
        # 'execute_arm_motion' 是机械臂 Action 服务端监听的服务名称
        self._action_client = ActionClient(self, ArmCommand, 'execute_arm_motion')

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
            # 订阅来自 arm_bringup 中专有控制代码发布的话题（仍使用 String 接收）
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
                    # 转换指令并发送
                    self.process_and_send_cmd(user_cmd)
            except (KeyboardInterrupt, SystemExit):
                break

    def upper_control_callback(self, msg):
        """
        接收来自 arm_bringup 的 String 指令，转换后作为 Action 发送
        """
        cmd_string = msg.data.strip()
        self.get_logger().info(f'【接收模式】收到来自 arm_bringup 专有控制代码的指令字符串: "{cmd_string}"')
        
        # 转换指令并发送
        self.process_and_send_cmd(cmd_string)

    def process_and_send_cmd(self, cmd_string):
        """
        验证输入的指令字符串并将其转换为对应的整型发送
        """
        if cmd_string in CMD_MAPPING:
            cmd_id = CMD_MAPPING[cmd_string]
            self.send_action_goal(cmd_id)
        else:
            self.get_logger().warn(f'收到无效的控制指令: "{cmd_string}"，已忽略。')

    def send_action_goal(self, cmd_id):
        """
        通过 ActionClient 异步发送整型 Goal
        """
        self.get_logger().info('正在等待 Action 服务端上线...')
        if not self._action_client.wait_for_server(timeout_sec=2.0):
            self.get_logger().error('Action 服务端未上线，指令发送失败！')
            return

        # 填充整型类型的 Action 目标
        goal_msg = ArmCommand.Goal()
        goal_msg.command = cmd_id

        self.get_logger().info(f'已向服务端发送整型指令目标: {cmd_id}')
        
        # 异步发送 Goal，并注册执行过程中的反馈回调函数（feedback_callback）
        self._send_goal_future = self._action_client.send_goal_async(
            goal_msg,
            feedback_callback=self.feedback_callback
        )
        # 注册“目标是否被接受”的响应回调
        self._send_goal_future.add_done_callback(self.goal_response_callback)

    def goal_response_callback(self, future):
        """
        当服务端响应“是否接受该动作目标”时的回调函数
        """
        goal_handle = future.result()
        if not goal_handle.accepted:
            self.get_logger().warn('任务目标被机械臂服务端拒绝！')
            return

        self.get_logger().info('任务目标已被接受，正在执行中...')
        # 目标被接受后，继续异步等待最终结果
        self._get_result_future = goal_handle.get_result_async()
        self._get_result_future.add_done_callback(self.get_result_callback)

    def feedback_callback(self, feedback_msg):
        """
        接收进度反馈（反馈数据结构已修改为 int32 status）
        """
        feedback = feedback_msg.feedback
        self.get_logger().info(f'【执行进度反馈】: 当前状态码 {feedback.status}')

    def get_result_callback(self, future):
        """
        接收最终执行结果（结果数据结构已修改为 bool success 和 int32 error_code）
        """
        result = future.result().result
        if result.success:
            self.get_logger().info(f'【执行成功】! 错误码: {result.error_code}')
        else:
            self.get_logger().error(f'【执行失败】! 错误码: {result.error_code}')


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