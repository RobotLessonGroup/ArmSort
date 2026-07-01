import rclpy
from rclpy.node import Node
from rclpy.action import ActionServer  # 导入 Action 服务端库
import time
import sys

# 导入你之前编译好的整型 Action 接口
from arm_interfaces.action import ArmCommand 

# 从您的 arm_sdk 包中导入 MQTT 客户端类和动作类
from arm_sdk.hqyj_mqtt import MQTTClient
from arm_sdk.action_pack import ArmActionPack

# ===================================================
# 核心引入：导入配置文件读取工具
# ===================================================
from arm_sdk.arm_info import get_arm_info

class ArmControlNode(Node):
    def __init__(self):
        super().__init__('arm_control_node')
        self.get_logger().info('机械臂控制服务端启动中...')

        # ===================================================
        # 1. 尝试从本地 .smartarm/arm_info.yml 读取配置作为参数默认值
        # ===================================================
        try:
            config = get_arm_info()
            self.get_logger().info('成功读取并解析本地 .smartarm/arm_info.yml 配置文件。')
            
            # 提取下位机基本信息 (normal)
            normal_info = config.get('normal', {})
            default_name = normal_info.get('name', 'default_arm')
            
            self.get_logger().info(
                f"本机硬件信息 -> 名称: {default_name} | "
                f"序列号: {normal_info.get('serial_no', 'unknown_sn')} | "
                f"出厂日期: {normal_info.get('production_date', 'unknown_date')} | "
                f"型号: {normal_info.get('types_of_robotic_arms', 'unknown_type')}"
            )
            
            # 提取网络配置 (mqtt)
            mqtt_info = config.get('mqtt', {})
            default_ip = mqtt_info.get('ip', '127.0.0.1')
            default_port = mqtt_info.get('port', 1883)
            default_state_topic = mqtt_info.get('state_topic', f'{default_name}/state')
            default_control_topic = mqtt_info.get('control_topic', f'{default_name}/control')

        except Exception as e:
            # 如果本地无 YML 配置文件，安全降级至系统内置默认值
            self.get_logger().warn(f'未能在本地读取到有效的配置文件 ({e})，将使用系统内置默认值。')
            default_name = 'default_arm'
            default_ip = '127.0.0.1'
            default_port = 1883
            default_state_topic = 'default_arm/state'
            default_control_topic = 'default_arm/control'

        # ===================================================
        # 2. 声明并获取多机所需的 ROS 2 动态参数
        # ===================================================
        self.declare_parameter('robot_name', default_name)
        self.robot_name = self.get_parameter('robot_name').get_parameter_value().string_value

        self.declare_parameter('mqtt_ip', default_ip)
        self.declare_parameter('mqtt_port', default_port)
        self.declare_parameter('mqtt_state_topic', default_state_topic)
        self.declare_parameter('mqtt_control_topic', default_control_topic)

        # 获取参数值（支持通过命令行覆盖 YML 的默认配置）
        mqtt_ip = self.get_parameter('mqtt_ip').get_parameter_value().string_value
        mqtt_port = self.get_parameter('mqtt_port').get_parameter_value().integer_value
        state_topic = self.get_parameter('mqtt_state_topic').get_parameter_value().string_value
        control_topic = self.get_parameter('mqtt_control_topic').get_parameter_value().string_value

        self.get_logger().info(f'[{self.robot_name}] 初始化物理连接中...')
        self.get_logger().info(f'[{self.robot_name}] MQTT 配置 -> IP: {mqtt_ip}:{mqtt_port}, State: {state_topic}, Control: {control_topic}')

        # ===================================================
        # 3. 物理机械臂客户端连接初始化（动态传入参数）
        # ===================================================
        self.mqtt_client = MQTTClient(mqtt_ip, mqtt_port, state_topic, control_topic)
        if hasattr(self.mqtt_client, 'connect'):
            self.mqtt_client.connect()
        # ===================================================

        # 4. 动态声明 Action 服务端
        # 服务话题自动映射为：/{robot_name}/execute_arm_motion
        action_name = f'{self.robot_name}/execute_arm_motion'
        self._action_server = ActionServer(
            self,
            ArmCommand,
            action_name,
            self.execute_callback
        )
        
        # 5. 初始化控制指令到类方法的映射字典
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
        """
        处理来自特定客户端的执行目标请求
        """
        command_id = goal_handle.request.command
        self.get_logger().info(f'[{self.robot_name}] 收到 Action 运动目标，指令代号: {command_id}')
        
        # 准备 Feedback 反馈数据
        feedback_msg = ArmCommand.Feedback()
        
        # 匹配对应封装好的物理控制类方法
        action = self.command_map.get(command_id)
        
        success = False
        error_code = 0 

        if action:
            try:
                # 状态码 101：开始执行物理动作
                feedback_msg.status = 101
                goal_handle.publish_feedback(feedback_msg)
                
                self.get_logger().info(f'[{self.robot_name}] 正在执行物理动作方法: {action.__name__}')
                
                # 直接调用动作（物理阻塞直到到位）
                action(self.mqtt_client)
                time.sleep(13)  # 确保动作完成后再发送反馈
                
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

        # 设置目标状态机的最终状态
        if success:
            goal_handle.succeed()
            self.get_logger().info(f'[{self.robot_name}] 动作成功执行完毕，设置 Action 状态为：Succeed')
        else:
            goal_handle.abort()
            self.get_logger().error(f'[{self.robot_name}] 动作执行失败，设置 Action 状态为：Abort')

        # 返回最终的结果体
        result = ArmCommand.Result()
        result.success = success
        result.error_code = error_code
        return result

    def destroy_node(self):
        self.get_logger().info(f'[{self.robot_name}] 正在关闭控制服务端节点...')
        if hasattr(self.mqtt_client, 'disconnect'):
            self.mqtt_client.disconnect()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = ArmControlNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()