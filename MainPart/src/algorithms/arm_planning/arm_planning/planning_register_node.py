# arm_planning_register_node.py (保持不变，已与新 Service 架构完美兼容)
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json

class PlanningRegisterNode(Node):
    def __init__(self):
        super().__init__('planning_register_node')
        self.get_logger().info('机械臂全局注册中心启动中...')

        # 注册表：键为唯一序列号 (serial_no)，值为机械臂属性
        self.registered_arms = {}

        # 1. 订阅下位机发送的初始注册大包信息
        self.subscription = self.create_subscription(
            String,
            '/arm_registration',
            self.registration_callback,
            10
        )

        # 2. 订阅来自 Ping 监控节点的离线通知话题
        self.offline_subscription = self.create_subscription(
            String,
            '/arm_offline',
            self.offline_callback,
            10
        )

        # 3. 发布新发现的机械臂信息给 Ping 节点以启动心跳
        self.discovered_pub = self.create_publisher(String, '/arm_discovered', 10)
        self.get_logger().info('注册通道与自愈离线监听已就绪。')

    def registration_callback(self, msg):
        try:
            data = json.loads(msg.data)
            serial_no = data.get("serial_no")
            name = data.get("name", "unknown_arm")
            
            if not serial_no:
                return

            if serial_no not in self.registered_arms:
                self.get_logger().info(
                    f"【🆕 新设备上线并成功注册】: 名称={name} | "
                    f"SN={serial_no} | "
                    f"型号={data.get('types_of_robotic_arms', 'N/A')} | "
                    f"出厂日期={data.get('production_date', 'N/A')} | "
                    f"底层 IP={data.get('ip', 'N/A')}"
                )
                
                self.registered_arms[serial_no] = {
                    "name": name,
                    "production_date": data.get("production_date"),
                    "types_of_robotic_arms": data.get("types_of_robotic_arms"),
                    "ip": data.get("ip"),
                    "port": data.get("port")
                }

                discovered_msg = String()
                discovered_msg.data = msg.data
                self.discovered_pub.publish(discovered_msg)

        except json.JSONDecodeError:
            self.get_logger().error(f"解析注册报文 JSON 失败")

    def offline_callback(self, msg):
        try:
            data = json.loads(msg.data)
            serial_no = data.get("serial_no")
            name = data.get("name", "unknown")
            
            if serial_no in self.registered_arms:
                self.get_logger().warn(
                    f"【🔴 收到离线移除指令】: 机械臂 [{name}] (SN: {serial_no}) 已从注册表中移除。"
                )
                del self.registered_arms[serial_no]
                
        except Exception as e:
            self.get_logger().error(f"处理离线移除通知发生错误: {e}")


def main(args=None):
    rclpy.init(args=args)
    node = PlanningRegisterNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()