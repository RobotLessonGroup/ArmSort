import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 用于主动查询服务
from rclpy.qos import QoSProfile, DurabilityPolicy  # 用于配置历史缓存广播话题
import json

class PlanningRegisterNode(Node):
    def __init__(self):
        super().__init__('planning_register_node')
        self.get_logger().info('机械臂全局注册中心启动中...')

        # 注册表：键为唯一序列号 (serial_no)，值为机械臂属性字典
        self.registered_arms = {}

        # 1. 订阅下位机发送的初始注册大包信息
        self.subscription = self.create_subscription(
            String,
            '/arm_registration',
            self.registration_callback,
            10
        )

        # 2. 订阅来自 Ping 监控节点的离线通知话题（实现自愈）
        self.offline_subscription = self.create_subscription(
            String,
            '/arm_offline',
            self.offline_callback,
            10
        )

        # 3. 发布新发现的机械臂信息给 Ping 节点以启动心跳
        self.discovered_pub = self.create_publisher(String, '/arm_discovered', 10)

        # 4. 创建服务接口，允许其他节点（如 status_controller.py）主动查询已注册设备
        self.get_arms_service = self.create_service(
            Trigger,
            '/get_registered_arms',
            self.get_registered_arms_callback
        )

        # 5. 创建带“历史缓存(Transient Local)”的广播话题
        # 只要注册表发生变化（增/删），就会自动广播完整最新的设备名单。
        # 新启动的订阅端节点在连接瞬间即可收到最后一次发布的最新状态。
        qos_profile = QoSProfile(
            depth=1,
            durability=DurabilityPolicy.TRANSIENT_LOCAL
        )
        self.arms_list_pub = self.create_publisher(String, '/registered_arms_list', qos_profile)
        
        # 初始化发布一次空列表
        self.publish_registered_arms_list()
        self.get_logger().info('注册通道、主动查询服务和状态广播话题已准备就绪！')

    def publish_registered_arms_list(self):
        """
        辅助函数：将当前的注册字典序列化为 JSON 并发布到广播话题上
        """
        msg = String()
        msg.data = json.dumps(self.registered_arms)
        self.arms_list_pub.publish(msg)

    def get_registered_arms_callback(self, request, response):
        """
        服务回调函数：处理来自 status_controller.py 等客户端的查询请求
        """
        response.success = True
        response.message = json.dumps(self.registered_arms)
        return response

    def registration_callback(self, msg):
        """
        处理下位机的上线注册请求
        """
        try:
            data = json.loads(msg.data)
            serial_no = data.get("serial_no")
            name = data.get("name", "unknown_arm")
            
            if not serial_no:
                return

            # 如果是新设备，加入注册表并向外广播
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

                # 1. 触发新设备发现通知（发送给 ping 监控节点开始检测心跳）
                discovered_msg = String()
                discovered_msg.data = msg.data
                self.discovered_pub.publish(discovered_msg)
                
                # 2. 广播更新后的注册设备名单
                self.publish_registered_arms_list()

        except json.JSONDecodeError:
            self.get_logger().error("解析注册报文 JSON 失败")

    def offline_callback(self, msg):
        """
        处理 Ping 节点发出的离线清除通知
        """
        try:
            data = json.loads(msg.data)
            serial_no = data.get("serial_no")
            name = data.get("name", "unknown")
            
            if serial_no in self.registered_arms:
                self.get_logger().warn(
                    f"【🔴 收到离线移除指令】: 机械臂 [{name}] (SN: {serial_no}) 已从注册表中移除。"
                )
                del self.registered_arms[serial_no]
                
                # 广播更新后的注册设备名单
                self.publish_registered_arms_list()
                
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