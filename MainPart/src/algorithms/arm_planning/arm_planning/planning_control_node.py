import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from rclpy.action import ActionClient  # 导入 Action 客户端库
from rclpy.executors import MultiThreadedExecutor  # 核心修改：引入多线程执行器
from rclpy.callback_groups import ReentrantCallbackGroup  # 核心修改：引入并发回调组
import sys
import threading
import json  # 导入 JSON 解析库

# 导入编译好的整型 Action 接口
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
        
        # 创建可重入回调组，确保多机网络请求与多话题响应之间互不阻塞
        self.callback_group = ReentrantCallbackGroup()
        
        # 1. 初始化动态 Action 客户端字典，键为机器人名称，值为对应的 ActionClient 实例
        self.action_clients = {}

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
            # 订阅来自 /upper_control_cmd 的 JSON 格式字符串指令（绑定回调组）
            self.auto_sub = self.create_subscription(
                String,
                '/upper_control_cmd', 
                self.upper_control_callback,
                10,
                callback_group=self.callback_group
            )

        # 4. 【新增】：通用字符串指令订阅接口，默认对所有模式开放
        # 支持格式："指令" 或 "机器人名称 指令"
        self.cmd_sub = self.create_subscription(
            String,
            '/planning_command',
            self.simple_command_callback,
            10,
            callback_group=self.callback_group
        )
        self.get_logger().info('已创建简单字符串指令订阅话题: /planning_command')

    def get_action_client(self, robot_name):
        """
        根据机器人名称动态获取或创建对应的 ActionClient
        """
        if robot_name not in self.action_clients:
            # 拼接得到该机器人特有的 Action 命名空间话题，例如 /Arm_A/execute_arm_motion
            action_topic = f'/{robot_name}/execute_arm_motion'
            self.get_logger().info(f'正在创建并注册指向 [{robot_name}] 的动作客户端，话题为: {action_topic}')
            
            # 核心修改：将动态创建 of ActionClient 同样绑定到并发回调组中
            self.action_clients[robot_name] = ActionClient(
                self, 
                ArmCommand, 
                action_topic, 
                callback_group=self.callback_group
            )
        return self.action_clients[robot_name]

    def user_input_loop(self):
        """
        手动键盘模式：支持指定具体的机器人名称
        """
        print("\n================== 机械臂多机控制指令终端 ==================")
        print("指令格式说明:")
        print("  - 格式一: [指令] (默认发送给 default_arm，如: bow)")
        print("  - 格式二: [机器人名称] [指令] (发送给指定机器人，如: Arm_A bow)")
        print("\n动作指令代号:")
        print("  - 'init'  : 恢复初始状态")
        print("  - 'bow'   : 执行鞠躬动作")
        print("  - '0'     : 预备状态并松开爪子")
        print("  - '1'~'4' : 抓取位置 1 ~ 4")
        print("  - '5'~'8' : 放置位置 5 ~ 8")
        print("  - 'exit'  : 退出程序")
        print("==========================================================")

        while rclpy.ok():
            try:
                user_input = input("\n请输入控制指令 >> ").strip()
                if user_input == 'exit':
                    print("正在关闭上层控制端...")
                    rclpy.shutdown()
                    sys.exit(0)
                
                if user_input:
                    # 分割用户输入，支持指定机器人
                    parts = user_input.split()
                    if len(parts) >= 2:
                        robot_name = parts[0]
                        user_cmd = parts[1]
                    else:
                        robot_name = "default_arm"
                        user_cmd = parts[0]
                    
                    self.process_and_send_cmd(robot_name, user_cmd)
            except (KeyboardInterrupt, SystemExit):
                break

    def simple_command_callback(self, msg):
        """
        【新增】：处理来自 /planning_command 话题的指令
        支持通过简单的标准 ROS 2 话题发布工具发送字符串指令
        """
        raw_data = msg.data.strip()
        if not raw_data:
            return
        
        parts = raw_data.split()
        if len(parts) >= 2:
            robot_name = parts[0]
            user_cmd = parts[1]
        else:
            robot_name = "default_arm"
            user_cmd = parts[0]
            
        self.get_logger().info(f'【话题接口】收到控制指令 -> 目标机型: {robot_name}, 指令内容: {user_cmd}')
        self.process_and_send_cmd(robot_name, user_cmd)

    def upper_control_callback(self, msg):
        """
        接收并解析来自自动决策控制端的 JSON 指令字符串
        """
        cmd_string_raw = msg.data.strip()
        self.get_logger().info(f'【接收模式】收到原始指令数据: "{cmd_string_raw}"')
        
        try:
            # 解析 JSON 报文
            data = json.loads(cmd_string_raw)
            robot_name = data.get("name", "default_arm")
            serial_no = data.get("serial_no", "unknown_sn")
            cmd_type = data.get("type", "")
            content = str(data.get("content", "")).strip()

            if cmd_type == "action":
                self.get_logger().info(f'解析成功 -> 目标机型: {robot_name} (SN: {serial_no}), 指令内容: {content}')
                self.process_and_send_cmd(robot_name, content)
            else:
                self.get_logger().warn(f'收到非动作类型的指令类型: "{cmd_type}"，已忽略。')
                
        except json.JSONDecodeError:
            # 兼容处理非标准 JSON 格式的普通文本指令，默认路由至 default_arm
            self.get_logger().warn('指令非标准 JSON 格式，将作为普通字符串默认发送至 default_arm')
            self.process_and_send_cmd("default_arm", cmd_string_raw)

    def process_and_send_cmd(self, robot_name, cmd_string):
        """
        验证指令是否合法，并发送给对应机器人的 ActionClient
        """
        if cmd_string in CMD_MAPPING:
            cmd_id = CMD_MAPPING[cmd_string]
            self.send_action_goal(robot_name, cmd_id)
        else:
            self.get_logger().warn(f'针对 [{robot_name}] 收到无效的控制指令: "{cmd_string}"，已忽略。')

    def send_action_goal(self, robot_name, cmd_id):
        """
        通过对应的 Action 客户端异步发送 Goal，绑定机器人名称至回调中
        """
        client = self.get_action_client(robot_name)
        
        self.get_logger().info(f'[{robot_name}] 正在等待 Action 服务端上线...')
        if not client.wait_for_server(timeout_sec=2.0):
            self.get_logger().error(f'[{robot_name}] Action 服务端未上线，动作发送失败！')
            return

        # 填充 Action 目标
        goal_msg = ArmCommand.Goal()
        goal_msg.command = cmd_id

        self.get_logger().info(f'[{robot_name}] 已发送整型指令目标: {cmd_id}')
        
        # 核心修改：取消类成员变量 self._send_goal_future，改为局部变量，彻底防止多机竞态覆盖
        send_goal_future = client.send_goal_async(
            goal_msg,
            feedback_callback=lambda feedback_msg: self.feedback_callback(feedback_msg, robot_name)
        )
        send_goal_future.add_done_callback(
            lambda future: self.goal_response_callback(future, robot_name)
        )

    def goal_response_callback(self, future, robot_name):
        """
        服务端响应目标接收情况的回调（区分机器人名称）
        """
        goal_handle = future.result()
        if not goal_handle.accepted:
            self.get_logger().warn(f'[{robot_name}] 任务目标被机械臂服务端拒绝！')
            return

        self.get_logger().info(f'[{robot_name}] 任务目标已被接受，正在执行中...')
        
        # 核心修改：取消类成员变量 self._get_result_future，改为局部变量
        get_result_future = goal_handle.get_result_async()
        get_result_future.add_done_callback(
            lambda future: self.get_result_callback(future, robot_name)
        )

    def feedback_callback(self, feedback_msg, robot_name):
        """
        接收执行进度反馈（区分机器人名称）
        """
        feedback = feedback_msg.feedback
        self.get_logger().info(f'[{robot_name} 执行反馈]: 当前状态码 {feedback.status}')

    def get_result_callback(self, future, robot_name):
        """
        接收最终执行结果的回调（区分机器人名称）
        """
        result = future.result().result
        if result.success:
            self.get_logger().info(f'[{robot_name} 执行成功]! 错误码: {result.error_code}')
        else:
            self.get_logger().error(f'[{robot_name} 执行失败]! 错误码: {result.error_code}')


def main(args=None):
    rclpy.init(args=args)
    node = PlanningControlNode()
    
    # 核心修改：配合服务端的分布式升级，客户端同样采用多线程执行器
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        executor.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()

if __name__ == '__main__':
    main()