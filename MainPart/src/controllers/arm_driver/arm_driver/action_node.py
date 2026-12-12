import rclpy
from rclpy.node import Node
from rclpy.action import ActionServer  
from rclpy.executors import MultiThreadedExecutor  # 引入多线程执行器
from rclpy.callback_groups import ReentrantCallbackGroup  # 引入并发回调组
import time
from threading import Lock

from arm_interfaces.action import ArmCommand  
from arm_sdk.hqyj_mqtt import MQTTClient
from arm_sdk.action_pack import ArmActionPack
from arm_sdk.arm_info import get_arm_info

class ArmControlNode(Node):
    def __init__(self):
        super().__init__('arm_control_node')
        self.get_logger().info('机械臂控制服务端启动中...')

        # 使用可重入回调组，允许 Action 服务端并发处理请求
        self.callback_group = ReentrantCallbackGroup()
        self._motion_lock = Lock()

        # ===================================================
        # 1. 尝试从本地读取配置作为参数默认值
        # ===================================================
        try:
            config = get_arm_info()
            self.get_logger().info('成功读取并解析本地 .smartarm/arm_info.yml 配置文件。')
            
            normal_info = config.get('normal', {})
            default_name = normal_info.get('name', 'default_arm')
            
            self.get_logger().info(
                f"本机硬件信息 -> 名称: {default_name} | "
                f"序列号: {normal_info.get('serial_no', 'unknown_sn')} | "
                f"出厂日期: {normal_info.get('production_date', 'unknown_date')} | "
                f"型号: {normal_info.get('types_of_robotic_arms', 'unknown_type')}"
            )
            
            mqtt_info = config.get('mqtt', {})
            default_ip = mqtt_info.get('ip', '127.0.0.1')
            default_port = mqtt_info.get('port', 1883)
            default_state_topic = mqtt_info.get('state_topic', 'state')
            default_control_topic = mqtt_info.get('control_topic', 'control')

        except Exception as e:
            self.get_logger().warn(f'未能在本地读取到有效的配置文件 ({e})，将使用系统内置默认值。')
            default_name = 'default_arm'
            default_ip = '127.0.0.1'
            default_port = 1883
            default_state_topic = 'state'
            default_control_topic = 'control'

        # ===================================================
        # 2. 声明并获取 ROS 2 参数
        # ===================================================
        self.declare_parameter('robot_name', default_name)
        self.robot_name = self.get_parameter('robot_name').get_parameter_value().string_value

        self.declare_parameter('mqtt_ip', default_ip)
        self.declare_parameter('mqtt_port', default_port)
        self.declare_parameter('mqtt_state_topic', default_state_topic)
        self.declare_parameter('mqtt_control_topic', default_control_topic)

        mqtt_ip = self.get_parameter('mqtt_ip').get_parameter_value().string_value
        mqtt_port = self.get_parameter('mqtt_port').get_parameter_value().integer_value
        state_topic = self.get_parameter('mqtt_state_topic').get_parameter_value().string_value
        control_topic = self.get_parameter('mqtt_control_topic').get_parameter_value().string_value

        self.get_logger().info(f'[{self.robot_name}] 初始化物理连接中...')

        # ===================================================
        # 3. 物理机械臂客户端连接
        # ===================================================
        self.mqtt_client = MQTTClient(mqtt_ip, mqtt_port, state_topic, control_topic)

        # 5. 动态声明 Action 服务端（绑定回调组）
        action_name = f'{self.robot_name}/execute_arm_motion'
        self._action_server = ActionServer(
            self,
            ArmCommand,
            action_name,
            execute_callback=self.execute_callback,
            callback_group=self.callback_group
        )
        
        # 6. 指令映射字典
        self.command_map = {
            9: ArmActionPack.restore_initial_state,        # 原先的 "init"
            10: ArmActionPack.bow,                         # 原先的 "bow"
            0: ArmActionPack.standby_and_release_claw,     # 原先的 "0"
            1: ArmActionPack.pick_up_from_position_1,     # 原先的 "1"
            2: ArmActionPack.pick_up_from_position_2,     # 原先的 "2"
            3: ArmActionPack.pick_up_from_position_3,     # 原先的 "3"
            4: ArmActionPack.pick_up_from_position_4,     # 原先的 "4"
            5: ArmActionPack.place_at_position_5,         # 原先的 "5"
            6: ArmActionPack.place_at_position_6,         # 原先的 "6"
            7: ArmActionPack.place_at_position_7,         # 原先的 "7"
            8: ArmActionPack.place_at_position_8,         # 原先的 "8"      
        }
        self.get_logger().info(f'[{self.robot_name}] Action 服务端已上线，监听话题: {action_name}')

    def execute_callback(self, goal_handle):
        """一台机械臂同时只允许执行一个动作。冲突请求直接失败，避免延迟执行。"""
        if not self._motion_lock.acquire(blocking=False):
            goal_handle.abort()
            result = ArmCommand.Result()
            result.success = False
            result.error_code = 409
            return result
        try:
            return self._run_command(goal_handle)
        finally:
            self._motion_lock.release()

    def _run_command(self, goal_handle):
        command_id = goal_handle.request.command
        self.get_logger().info(f'[{self.robot_name}] 收到 Action 运动目标，指令代号: {command_id}')
        
        feedback_msg = ArmCommand.Feedback()
        action = self.command_map.get(command_id)
        
        success = False
        error_code = 0 

        if action:
            try:
                # 状态码 101：开始执行物理动作
                feedback_msg.status = 101
                goal_handle.publish_feedback(feedback_msg)
                
                self.get_logger().info(f'[{self.robot_name}] 正在执行物理动作方法: {action.__name__}')
                
                action(self.mqtt_client)

                # 硬件协议未提供完成回执，保留原有的动作等待时间。
                duration = 13.0
                start_time = time.monotonic()
                while time.monotonic() - start_time < duration:
                    if goal_handle.is_cancel_requested:
                        goal_handle.canceled()
                        result = ArmCommand.Result()
                        result.success = False
                        result.error_code = 401
                        return result
                    time.sleep(0.1)

                # 状态码 200：动作执行圆满完成
                feedback_msg.status = 200
                goal_handle.publish_feedback(feedback_msg)
                
                success = True
                error_code = 0
            except Exception as e:
                self.get_logger().error(f'[{self.robot_name}] 执行物理动作发生异常: {e}')
                success = False
                error_code = 400  
        else:
            self.get_logger().warn(f'[{self.robot_name}] 收到未知的 Action 目标指令代号: {command_id}')
            success = False
            error_code = 404  

        # 设置最终状态
        if success:
            goal_handle.succeed()
            self.get_logger().info(f'[{self.robot_name}] 动作成功执行完毕，设置 Action 状态为：Succeed')
        else:
            goal_handle.abort()
            self.get_logger().error(f'[{self.robot_name}] 动作执行失败，设置 Action 状态为：Abort')

        result = ArmCommand.Result()
        result.success = success
        result.error_code = error_code
        return result

    def destroy_node(self):
        self.get_logger().info(f'[{self.robot_name}] 正在关闭控制服务端节点...')
        self.mqtt_client.disconnect()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = ArmControlNode()
    
    # 【优化点】使用 MultiThreadedExecutor 代替单线程 spin，释放多线程潜力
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