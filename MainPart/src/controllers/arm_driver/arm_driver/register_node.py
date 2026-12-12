# register_node.py (下位机)
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 导入 ROS 2 标准触发服务
import json
import time

# 导入底层配置读取工具
from arm_sdk.arm_info import get_arm_info

class RegisterNode(Node):
    def __init__(self):
        super().__init__('register_node')
        self.get_logger().info('机械臂下位机注册与心跳节点启动中...')
        
        # 1. 尝试从本地隐藏目录读取配置
        try:
            config = get_arm_info()
            normal_info = config.get('normal', {})
            self.robot_name = normal_info.get('name', 'default_arm')
            self.serial_no = normal_info.get('serial_no', 'unknown_sn')
            self.prod_date = normal_info.get('production_date', 'unknown_date')
            self.arm_type = normal_info.get('types_of_robotic_arms', 'unknown_type')
            
            mqtt_info = config.get('mqtt', {})
            self.mqtt_ip = mqtt_info.get('ip', '127.0.0.1')
            self.mqtt_port = mqtt_info.get('port', 1883)
            
            self.get_logger().info(f'[{self.robot_name}] 本地 YML 配置加载成功。')
        except Exception as e:
            self.get_logger().warn(f'未能读取到本地配置文件 ({e})，将使用系统内置默认值。')
            self.robot_name = 'default_arm'
            self.serial_no = 'unknown_sn'
            self.prod_date = 'unknown_date'
            self.arm_type = 'unknown_type'
            self.mqtt_ip = '127.0.0.1'
            self.mqtt_port = 1883

        # 2. 状态控制变量
        self.is_registered = False   # 记录上位机是否已注册连接
        self.last_ping_time = 0.0    # 记录最后一次收到心跳（服务呼叫）的时间

        # 3. 创建注册大包发布者
        self.register_pub = self.create_publisher(String, '/arm_registration', 10)
        
        self.registry_sub = self.create_subscription(
            String, '/registered_arms_list', self.registry_callback,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))

        # 4. 创建专属的心跳 Service 服务端
        # 服务话题自动映射为：/{robot_name}/ping
        self.ping_service = self.create_service(
            Trigger,
            f'/{self.robot_name}/ping',
            self.handle_ping_service
        )
        
        # 5. 创建定时器
        # 定时器 A：周期性广播当前设备注册大包（未连接状态下每 3 秒一次）
        self.registration_timer = self.create_timer(3.0, self.publish_registration_heartbeat)
        
        # 定时器 B：看门狗，每 1 秒在后台检测一次与上位机的连接状态
        self.watchdog_timer = self.create_timer(1.0, self.watchdog_callback)

    def registry_callback(self, msg):
        """Re-register after the registry restarts even if ping is still running."""
        try:
            arms = json.loads(msg.data)
            if not any(info.get('name') == self.robot_name and info.get('status') == 'online'
                       for info in arms.values()):
                self.is_registered = False
                self.publish_registration_heartbeat()
        except (ValueError, TypeError, AttributeError) as exc:
            self.get_logger().warn(f"解析注册表失败: {exc}")

    def publish_registration_heartbeat(self):
        """
        阶段一：未注册时，周期性发送 JSON 注册大包。
        一旦与上位机成功握手并转入 Service 维持阶段，此广播会自动挂起。
        """
        if self.is_registered:
            return

        try:
            register_data = {
                "name": self.robot_name,
                "serial_no": self.serial_no,
                "production_date": self.prod_date,
                "types_of_robotic_arms": self.arm_type,
                "ip": self.mqtt_ip,
                "port": self.mqtt_port
            }
            
            msg = String()
            msg.data = json.dumps(register_data)
            self.register_pub.publish(msg)
            self.get_logger().info(f'[{self.robot_name}] 正在广播初始设备注册报文，等待上位机建立连接...')
            
        except Exception as e:
            self.get_logger().error(f'发布设备注册信息时发生异常: {e}')

    def handle_ping_service(self, request, response):
        """
        阶段二（服务响应）：处理来自上位机针对本设备的 Service 呼叫
        由于服务呼叫成功即代表握手存活，我们不再需要手动 publish pong，直接给 Response 赋值返回即可。
        """
        self.last_ping_time = time.monotonic()
        
        if not self.is_registered:
            self.is_registered = True
            self.get_logger().info(f'[{self.robot_name}] 🔴 上位机建立握手成功！大包广播已挂起，转为双向 Service 心跳监控状态。')
        
        # 给服务响应赋值
        response.success = True
        response.message = "pong"
        return response

    def watchdog_callback(self):
        """
        阶段三（看门狗监控）：监控双向心跳服务是否超时未被呼叫
        """
        if not self.is_registered:
            return

        current_time = time.monotonic()
        # 10.0 秒内如果没有收到来自上位机的服务呼叫，判定为超时断开
        if current_time - self.last_ping_time > 10.0:
            self.get_logger().error(
                f'[{self.robot_name}] ⚠️ 失去与上位机的心跳连接！(Service 心跳监控中断超时)'
            )
            self.get_logger().info(f'[{self.robot_name}] 重新切回初始注册广播状态，尝试自愈重新上线...')
            
            # 重置注册状态，重新让定时器 A 开始高频广播注册大包
            self.is_registered = False


def main(args=None):
    rclpy.init(args=args)
    node = RegisterNode()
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