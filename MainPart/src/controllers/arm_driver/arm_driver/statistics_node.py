#!/usr/bin/env python3
# statistics_node.py (下位机)
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json

# 导入下位机底层配置读取工具
from arm_sdk.arm_info import get_arm_info

class StatisticsNodeLower(Node):
    def __init__(self):
        super().__init__('statistics_node_lower')
        self.get_logger().info('下位机统计辅助节点启动（专属负责触发 /arm_discovered）...')

        # 1. 尝试从本地隐藏目录读取配置，获取当前机械臂的唯一身份信息
        try:
            config = get_arm_info()
            normal_info = config.get('normal', {})
            self.robot_name = normal_info.get('name', 'default_arm')
            self.serial_no = normal_info.get('serial_no', 'unknown_sn')
            self.get_logger().info(f'[{self.robot_name}] 本地 YML 配置加载成功。')
        except Exception as e:
            self.get_logger().warn(f'未能读取到本地配置文件 ({e})，将使用系统内置默认值。')
            self.robot_name = 'default_arm'
            self.serial_no = 'unknown_sn'

        # 2. 创建发布者，直接发布至全局发现话题 /arm_discovered
        self.discovered_pub = self.create_publisher(String, '/arm_discovered', 10)

        # 3. 创建定时器：每 5.0 秒广播一次，确保上位机能稳定接收并完成自动连接
        self.timer = self.create_timer(5.0, self.publish_discovered)

    def publish_discovered(self):
        """
        向全局发布 /arm_discovered 广播，触发上位机对该设备的注册发现
        """
        try:
            register_data = {
                "name": self.robot_name,
                "serial_no": self.serial_no
            }
            msg = String()
            msg.data = json.dumps(register_data)
            self.discovered_pub.publish(msg)
            self.get_logger().info(f'[{self.robot_name}] 已广播 /arm_discovered，触发上位机统计与心跳机制。')
        except Exception as e:
            self.get_logger().error(f'发布 /arm_discovered 时发生异常: {e}')


def main(args=None):
    rclpy.init(args=args)
    node = StatisticsNodeLower()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()

if __name__ == '__main__':
    main()