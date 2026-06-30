import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String
import threading
import sys

# 导入底层硬件 SDK 客户端
from arm_sdk.hqyj_mqtt import MQTTClient

class ArmStatusNode(Node):
    def __init__(self):
        super().__init__('arm_status_node')
        self.get_logger().info('状态回传与模拟节点启动中...')

        # 1. 声明并读取参数
        self.declare_parameter('broker_ip', '127.0.0.1')
        self.declare_parameter('port', 1883)
        # 参数：manual_status 
        # - False: 正常模式（读取并回传物理硬件真实数据）
        # - True : 测试模式（允许手动调试[上线]、[离线]、[检修]、[故障恢复]状态）
        self.declare_parameter('manual_status', False)

        broker_ip = self.get_parameter('broker_ip').get_parameter_value().string_value
        port = self.get_parameter('port').get_parameter_value().integer_value
        self.manual_status = self.get_parameter('manual_status').get_parameter_value().bool_value

        # 2. 初始化底层硬件只读连接（只读，即使没有真机连接，捕获异常即可）
        self.mqtt_client = MQTTClient(broker_ip, port, "state", "control")
        try:
            if hasattr(self.mqtt_client, 'connect'):
                self.mqtt_client.connect()
        except Exception as e:
            self.get_logger().warn(f'初始化 MQTT 连接失败（如处于纯软件测试模式可忽略）: {e}')

        self.joint_names = ['joint_1', 'joint_2', 'joint_3', 'joint_4', 'joint_5', 'joint_6']

        # 3. 初始化变量
        self.current_angles = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        
        # === 核心设计：定义状态映射字典 ===
        self.arm_status_string = "ONLINE"  # 默认状态为 [上线]

        self.status_mapping = {
            "1": "ONLINE",        # 上线
            "2": "OFFLINE",       # 离线
            "3": "MAINTENANCE",   # 检修
            "4": "RECOVERY"       # 故障恢复
        }
        
        self.status_zh_mapping = {
            "ONLINE": "上线 [ONLINE]",
            "OFFLINE": "离线 [OFFLINE]",
            "MAINTENANCE": "检修 [MAINTENANCE]",
            "RECOVERY": "故障恢复 [RECOVERY]"
        }

        # 4. 创建发布者
        self.joint_pub = self.create_publisher(JointState, '/joint_states', 10)
        self.status_pub = self.create_publisher(String, '/arm_status', 10)

        # 5. 根据模式执行不同逻辑
        if self.manual_status:
            self.get_logger().info('检测到【测试模式】：已启动终端手动调状态线程。')
            self.input_thread = threading.Thread(target=self.manual_input_loop)
            self.input_thread.daemon = True
            self.input_thread.start()
        else:
            self.get_logger().info('检测到【正常模式】：将自动高频回传物理电机的真实状态。')

        # 6. 创建定时器，以 20Hz（每 0.05 秒一次）循环发布状态
        self.timer = self.create_timer(0.05, self.timer_callback)

    def manual_input_loop(self):
        """
        测试模式下的手动调状态逻辑：通过输入数字切换机器状态
        """
        print("\n================== 机械臂状态手动调试终端 ==================")
        print("请输入对应数字进行机械臂状态调动:")
        print("  [1] : 调动为 -> 上线 (ONLINE)")
        print("  [2] : 调动为 -> 离线 (OFFLINE)")
        print("  [3] : 调动为 -> 检修 (MAINTENANCE)")
        print("  [4] : 调动为 -> 故障恢复 (RECOVERY)")
        print("  [exit] : 退出程序")
        print("==========================================================")

        while rclpy.ok():
            try:
                user_input = input("\n请选择调动状态 (输入1-4) >> ").strip()
                if user_input == 'exit':
                    rclpy.shutdown()
                    sys.exit(0)

                # 根据输入匹配状态并更新
                if user_input in self.status_mapping:
                    self.arm_status_string = self.status_mapping[user_input]
                    zh_name = self.status_zh_mapping[self.arm_status_string]
                    self.get_logger().info(f'【手动调状态】状态成功调动为: {zh_name}')
                else:
                    print("输入错误！请输入数字 1、2、3、4 或输入 exit 退出。")
            except (KeyboardInterrupt, SystemExit):
                break

    def timer_callback(self):
        # A. 关节角度发布
        joint_state = JointState()
        joint_state.header.stamp = self.get_clock().now().to_msg()
        joint_state.name = self.joint_names

        if self.manual_status:
            # 调试模式下：如果处于“离线”或“检修”，关节角度清零（模拟不可用）
            if self.arm_status_string in ["OFFLINE", "MAINTENANCE"]:
                joint_state.position = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
            else:
                joint_state.position = self.current_angles
        else:
            # 正常模式下调用物理 SDK 获取真实的电机角度
            try:
                real_angles = self.mqtt_client.get_current_angles()
                joint_state.position = real_angles
                self.current_angles = real_angles  # 缓存真实角度
            except Exception as e:
                self.get_logger().warn(f'读取机械臂关节位置失败: {e}')
                return

        self.joint_pub.publish(joint_state)

        # B. 发布通用运行状态数据
        status_msg = String()
        if self.manual_status:
            # 直接发布手动调试的状态字符
            status_msg.data = self.arm_status_string
        else:
            # 正常模式下，读取物理硬件的真实连接和报错状态
            try:
                is_connected = self.mqtt_client.is_connected() if hasattr(self.mqtt_client, 'is_connected') else True
                if is_connected:
                    status_msg.data = "ONLINE"       # 正常在线，即上线
                else:
                    status_msg.data = "OFFLINE"      # 硬件断开，即离线
            except Exception as e:
                status_msg.data = "OFFLINE"

        self.status_pub.publish(status_msg)

    def destroy_node(self):
        self.get_logger().info('正在关闭状态节点...')
        if hasattr(self.mqtt_client, 'disconnect'):
            self.mqtt_client.disconnect()
        super().destroy_node()

def main(args=None):
    rclpy.init(args=args)
    node = ArmStatusNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()