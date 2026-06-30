import rclpy
from rclpy.node import Node
from std_msgs.msg import String

# 从您的 arm_sdk 包中导入 MQTT 客户端类和重构后的动作类
from arm_sdk.hqyj_mqtt import MQTTClient
from arm_sdk.action_pack import ArmActionPack

class ArmControlNode(Node):
    def __init__(self):
        super().__init__('arm_control_node')
        self.get_logger().info('机械臂订阅控制节点启动中...')

        # ===================================================
        # 1. 插入您提供的初始化与订阅开头代码
        # ===================================================
        self.subscription = self.create_subscription(
            String,
            'chatter',
            self.listener_callback,
            10)
        self.subscription  # 防止变量被垃圾回收 (Python特性)
        
        # 使用您指定的参数初始化物理机械臂的客户端连接
        self.mqtt_client = MQTTClient("127.0.0.1", 1883, "state", "control")
        # ===================================================
        
        # 建立物理连接（假设您的 SDK 在实例化后需要显式连接，或者它在构造函数中已自动连接）
        # 如果您的 SDK 包含了连接方法，建议在此处调用：
        if hasattr(self.mqtt_client, 'connect'):
            self.mqtt_client.connect()

        # 2. 将此客户端实例注入到类变量中，以便后续通过类方法直接使用
        ArmActionPack.initialize(self.mqtt_client)

        # 3. 初始化控制指令到类方法的映射字典
        self.command_map = {
            "init": ArmActionPack.restore_initial_state,
            "bow": ArmActionPack.bow,
            "0": ArmActionPack.standby_and_release_claw,
            "1": ArmActionPack.pick_up_from_position_1,
            "2": ArmActionPack.pick_up_from_position_2,
            "3": ArmActionPack.pick_up_from_position_3,
            "4": ArmActionPack.pick_up_from_position_4,
            "5": ArmActionPack.place_at_position_5,
            "6": ArmActionPack.place_at_position_6,
            "7": ArmActionPack.place_at_position_7,
            "8": ArmActionPack.place_at_position_8
        }

    def listener_callback(self, msg):
        """
        chatter 话题的订阅回调函数
        """
        self.get_logger().info(f'收到 chatter 话题指令: "{msg.data}"')
        
        # 匹配对应封装好的英文类方法
        action = self.command_map.get(msg.data)
        
        if action:
            try:
                self.get_logger().info(f'正在执行运动动作: {action.__name__}')
                # 直接通过类名调用执行运动指令
                action()
            except Exception as e:
                self.get_logger().error(f'执行机械臂动作发生异常: {e}')
        else:
            self.get_logger().warn(f'未知的 chatter 话题指令: "{msg.data}"')

    def destroy_node(self):
        self.get_logger().info('正在关闭控制节点...')
        # 如果您的 SDK 提供了断开连接的方法，在退出时进行安全清理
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